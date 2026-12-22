"""Public local DXF workflow: explicit file paths and verified copy-only output."""
from __future__ import annotations

import collections
from contextlib import contextmanager
from dataclasses import asdict
import json
from importlib.resources import files
import math
import os
from pathlib import Path
import shutil
import stat
import tempfile

import ezdxf
from jsonschema import Draft202012Validator

from .adapters.offline import OfflineAdapter
from .contracts.errors import CadError
from .contracts.operations import Plan, validate_plan
from .contracts.results import PlanResult, PlanStatus
from .contracts.units import check_document_units
from .hashing import sha256_file
from .services.verify import verify_result

SCOPE = "offline_dxf_geometry_only"
MAX_PLAN_BYTES = 2 * 1024 * 1024
TOLERANCE_MM = 1e-6
_SUPPORTED = frozenset({"create_layer", "add_polyline", "add_text", "insert_block", "add_dimension", "move_block", "copy_block", "rotate_block", "modify_text", "modify_mtext", "modify_line", "modify_lwpolyline", "update_block_attributes", "update_xdata", "delete_entity"})


class WorkflowError(Exception):
    def __init__(self, code: str, message: str, *, failed: bool = False):
        super().__init__(message)
        self.code, self.failed = code, failed


def _reject(code, message):
    raise WorkflowError(code, message)


def _failure(exc):
    if isinstance(exc, WorkflowError):
        return {"ok": False, "status": "failed" if exc.failed else "rejected", "scope": SCOPE,
                "error": {"code": exc.code, "message": str(exc)}}
    if isinstance(exc, CadError):
        return {"ok": False, "status": "rejected", "scope": SCOPE,
                "error": {"code": exc.code.value, "message": exc.message}}
    if isinstance(exc, (OSError, IOError)):
        return {"ok": False, "status": "failed", "scope": SCOPE,
                "error": {"code": "IO_ERROR", "message": "Unable to read or write the requested local file."}}
    return {"ok": False, "status": "failed", "scope": SCOPE,
            "error": {"code": "EXECUTION_FAILED", "message": f"Offline operation rejected by {type(exc).__name__}."}}


def _ok(status, **fields):
    return {"ok": True, "status": status, "scope": SCOPE, **fields}


def _path(raw: Path, suffix: str, *, new: bool = False) -> Path:
    """Reject nonlocal names and links, including Windows reparse points."""
    try:
        raw = Path(raw)
        if ".." in raw.parts or raw.suffix.lower() != suffix or (raw.drive and not raw.is_absolute()):
            _reject("PATH_INVALID", f"Expected a local {suffix} path without parent traversal.")
        if raw.drive.startswith("\\\\") or str(raw).startswith(("\\\\", "//")):
            _reject("PATH_INVALID", "Network and device paths are not supported.")
        if any(":" in part or part.rstrip(" .") != part or Path(part).is_reserved()
               for part in raw.parts if part != raw.anchor):
            _reject("PATH_INVALID", "Reserved or ambiguous path component.")
        p = Path(os.path.abspath(raw))
        chain = [*reversed(p.parents), p]
        for part in chain:
            try:
                st = part.lstat()
            except FileNotFoundError:
                if new and part == p:
                    continue
                _reject("PATH_INVALID", "Input or output parent does not exist.")
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
                _reject("PATH_INVALID", "Symbolic links and reparse points are not supported.")
            if part != p and not stat.S_ISDIR(st.st_mode):
                _reject("PATH_INVALID", "Parent is not a directory.")
            if part == p:
                if new:
                    _reject("OUTPUT_EXISTS", "Output and receipt must be new files; no overwrite.")
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    _reject("PATH_INVALID", "Input must be a regular, non-hardlinked file.")
        return p
    except (ValueError, TypeError):
        _reject("PATH_INVALID", "Malformed path.")


def _strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                _reject("INVALID_JSON", "Duplicate JSON object key.")
            result[key] = value
        return result
    def constant(_):
        _reject("INVALID_JSON", "Non-finite JSON number.")
    try:
        def floating(value):
            number = float(value)
            if not math.isfinite(number):
                _reject("INVALID_JSON", "Non-finite JSON number.")
            return number
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant, parse_float=floating)
    except (UnicodeError, ValueError, RecursionError):
        _reject("INVALID_JSON", "Plan must be a finite, valid UTF-8 JSON document.")


def _load_plan(p, source, source_hash):
    if p.stat().st_size > MAX_PLAN_BYTES:
        _reject("INVALID_JSON", "Plan exceeds maximum size (2 MiB).")
    with p.open("rb") as handle:
        raw = handle.read(MAX_PLAN_BYTES+1)
    if len(raw) > MAX_PLAN_BYTES:
        _reject("INVALID_JSON", "Plan exceeds maximum size (2 MiB).")
    data = _strict_json(raw)
    schema = json.loads(files("autocad_agentico").joinpath("plan.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    if not validator.is_valid(data):
        _reject("SCHEMA_INVALID", "Plan does not conform to the packaged operation schema.")
    plan = Plan.from_dict(data)
    # The identifier is metadata, never a path which is opened. Exact basename
    # or explicit source absolute path only; expected revision binds content.
    if plan.document_id != source.name and os.path.normcase(plan.document_id) != os.path.normcase(str(source)):
        _reject("DOCUMENT_MISMATCH", "document_id must match the explicit source basename or absolute path.")
    if plan.expected_revision != source_hash:
        _reject("DOCUMENT_CHANGED", "Plan expected_revision does not match the source SHA-256.")
    if any(op.kind not in _SUPPORTED for op in plan.ops):
        _reject("CAPABILITY_UNSUPPORTED", "Plan contains an operation not supported by the offline workflow.")
    import hashlib
    return plan, hashlib.sha256(raw).hexdigest()


def _drawing_no_external(path):
    try:
        drawing = ezdxf.readfile(path)
    except (ezdxf.DXFError, UnicodeError, ValueError):
        _reject("INVALID_DXF", "The source or result cannot be parsed as a DXF.")
    except OSError as exc:
        if "not a DXF" in str(exc) or "not a dxf" in str(exc).lower():
            _reject("INVALID_DXF", "The source or result cannot be parsed as a DXF.")
        raise
    for block in drawing.blocks:
        if getattr(block.block_record, "is_xref", False):
            _reject("EXTERNAL_REFERENCE", "DXF with external references is outside this offline workflow.")
    # Do not dereference XREF paths or linked files. Also refuse external image
    # references and underlays instead of treating them as editable geometry.
    if any(e.dxftype() in {"IMAGEDEF", "PDFDEFINITION", "DWFDEFINITION", "DGNDEFINITION"} for e in drawing.objects):
        _reject("EXTERNAL_REFERENCE", "DXF with external image/underlay references is unsupported.")
    return drawing


@contextmanager
def _snapshot(path):
    """Use a private immutable working copy; check original again on exit."""
    digest = sha256_file(path)
    with tempfile.TemporaryDirectory(prefix="agcad-read-") as temp:
        copy = Path(temp)/path.name
        shutil.copyfile(path, copy)
        if sha256_file(copy) != digest or sha256_file(path) != digest:
            _reject("DOCUMENT_CHANGED", "Input changed during snapshot.")
        yield copy, digest
        if sha256_file(path) != digest:
            _reject("DOCUMENT_CHANGED", "Input changed during processing.")


def _validate(snapshot, original, plan_path, digest):
    plan, plan_digest = _load_plan(plan_path, original, digest)
    drawing = _drawing_no_external(snapshot)
    check_document_units(drawing.header.get("$INSUNITS"))
    adapter = OfflineAdapter()
    validate_plan(plan, adapter.capabilities(), existing_layers={x.dxf.name for x in drawing.layers})
    plan.normalized()
    for op in plan.ops:
        block = getattr(op, "block_name", None)
        if block is not None and block not in drawing.blocks:
            _reject("BLOCK_NOT_FOUND", "Plan references a block definition absent from the source DXF.")
    return adapter, plan, plan_digest


def inspect_dxf(source: Path, *, include_entities=False) -> dict:
    try:
        source = _path(source, ".dxf")
        if type(include_entities) is not bool:
            _reject("VALIDATION_FAILED", "include_entities must be a boolean.")
        with _snapshot(source) as (snap, digest):
            _drawing_no_external(snap)
            adapter = OfflineAdapter(); info = adapter.inspect_document(adapter.open_document(snap))
            data = _ok("inspected", source=source.name, source_sha256=digest, insunits=info.insunits,
                       layers=info.layers, blocks=info.blocks, entity_count=len(info.entities),
                       entity_types=dict(collections.Counter(e["type"] for e in info.entities)),
                       capabilities=asdict(adapter.capabilities()), resources=info.resources)
            if include_entities: data["entities"] = info.entities
            json.dumps(data, allow_nan=False)
        return data
    except Exception as exc:
        return _failure(exc)


def validate_dxf_plan(source: Path, plan_path: Path) -> dict:
    try:
        source, plan_path = _path(source, ".dxf"), _path(plan_path, ".json")
        with _snapshot(source) as (snap, digest):
            _, plan, plan_digest = _validate(snap, source, plan_path, digest)
            data = _ok("validated", source=source.name, source_sha256=digest, plan_sha256=plan_digest,
                       operation_count=len(plan.ops), required_capabilities=sorted(plan.required_capabilities()),
                       validation="schema_contract_capabilities_and_source_metadata; no execution or approval")
        if sha256_file(plan_path) != plan_digest: _reject("DOCUMENT_CHANGED", "Plan changed during validation.")
        return data
    except Exception as exc:
        return _failure(exc)


def _verified(adapter, plan, base, candidate, digest, plan_digest):
    result = PlanResult(status=PlanStatus.OK, backend=adapter.name(), request_id=plan.request_id,
                        document_id=plan.document_id, revision_before=digest, output_path=str(candidate))
    checked = verify_result(adapter, base, plan, result, tolerance_mm=TOLERANCE_MM)
    data = {"scope": SCOPE, "source_sha256": digest, "plan_sha256": plan_digest,
            "output_sha256": checked.revision_after, "operation_count": len(plan.ops),
            "checks": [asdict(c) for c in checked.checks], "verified": checked.verified,
            "human_review_required": True, "electrical_acceptance": False}
    if not checked.verified:
        return {"ok": False, "status": "failed", **data,
                "error": {"code": "READBACK_FAILED", "message": "Independent readback did not match the plan."}}
    return {"ok": True, "status": "verified", **data}


def verify_dxf_plan(source: Path, plan_path: Path, output: Path) -> dict:
    try:
        source, plan_path, output = _path(source,".dxf"), _path(plan_path,".json"), _path(output,".dxf")
        if os.path.samefile(source, output):
            _reject("PATH_INVALID", "Output must differ from the source.")
        with _snapshot(source) as (snap,digest), _snapshot(output) as (candidate,out_digest):
            adapter, plan, plan_digest = _validate(snap,source,plan_path,digest)
            _drawing_no_external(candidate)
            data = _verified(adapter,plan,adapter.open_document(snap),candidate,digest,plan_digest)
            if data["output_sha256"] != out_digest: _reject("DOCUMENT_CHANGED", "Output changed during readback.")
        if sha256_file(plan_path) != plan_digest: _reject("DOCUMENT_CHANGED", "Plan changed during verification.")
        return data
    except Exception as exc: return _failure(exc)


def apply_dxf_plan(source: Path, plan_path: Path, output: Path, receipt_path: Path) -> dict:
    try:
        source, plan_path = _path(source,".dxf"), _path(plan_path,".json")
        output, receipt_path = _path(output,".dxf",new=True), _path(receipt_path,".json",new=True)
        # Stage each file on the same local filesystem as its intended final
        # name. os.link atomically creates the final file only if absent.
        with tempfile.TemporaryDirectory(dir=output.parent,prefix=".agcad-stage-") as stage, tempfile.TemporaryDirectory(dir=receipt_path.parent,prefix=".agcad-receipt-") as rs:
            candidate, receipt = Path(stage)/"result.dxf", Path(rs)/"receipt.json"
            with _snapshot(source) as (snap,digest):
                adapter, plan, plan_digest = _validate(snap, source, plan_path,digest)
                base = adapter.open_document(snap)
                applied = adapter.apply_plan(base,plan,candidate)
                if applied.status is not PlanStatus.OK:
                    raise WorkflowError("EXECUTION_FAILED", "Offline backend rejected the operation.",failed=True)
                _drawing_no_external(candidate)
                data = _verified(adapter,plan,base,candidate,digest,plan_digest)
                if not data["ok"]: return data
                data.update(source=source.name, output=output.name, receipt=receipt_path.name)
                receipt.write_text(json.dumps(data, ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
            if sha256_file(source) != digest or sha256_file(plan_path) != plan_digest:
                _reject("DOCUMENT_CHANGED", "Source or plan changed before commit.")
            _path(output,".dxf",new=True); _path(receipt_path,".json",new=True)
            linked_output = False; linked_receipt = False
            try:
                os.link(candidate,output); linked_output=True
                os.link(receipt,receipt_path); linked_receipt=True
                if sha256_file(output) != data["output_sha256"] or sha256_file(source) != digest or sha256_file(plan_path) != plan_digest:
                    _reject("DOCUMENT_CHANGED", "Source or output changed during commit.")
            except Exception:
                # Remove only links created by this invocation, and only if
                # they still point at the same staged file. Never unlink a
                # competing process's file or any source path.
                if linked_receipt and receipt_path.exists() and os.path.samefile(receipt,receipt_path): receipt_path.unlink()
                if linked_output and output.exists() and os.path.samefile(candidate,output): output.unlink()
                raise
            return data
    except FileExistsError:
        return _failure(WorkflowError("OUTPUT_EXISTS", "Output or receipt already exists; no overwrite."))
    except Exception as exc:
        return _failure(exc)
