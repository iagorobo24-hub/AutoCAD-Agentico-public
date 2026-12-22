"""Verificación independiente de un plan aplicado.

Las expectativas se derivan del plan (datos), no del algoritmo que creó
la geometría. Compara la relectura del documento de salida con cada
operación, sin reutilizar entidades entre operaciones.
"""

from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path
from typing import Any

from autocad_agentico.adapters.base import CadAdapter, DocumentInfo, DocumentRef
from autocad_agentico.contracts.operations import (
    AddDimension,
    AddPolyline,
    AddText,
    CopyBlock,
    CreateLayer,
    DeleteEntity,
    InsertBlock,
    ModifyLine,
    ModifyLwPolyline,
    ModifyMText,
    ModifyText,
    MoveBlock,
    Plan,
    RotateBlock,
    UpdateBlockAttributes,
    UpdateXData,
)
from autocad_agentico.contracts.results import Check, PlanResult, PlanStatus
from autocad_agentico.contracts.units import INSUNITS
from autocad_agentico.hashing import sha256_file


def _close(a: float, b: float, tol: float) -> bool:
    return math.isclose(a, b, rel_tol=0.0, abs_tol=tol)


def _same_point(a: Any, b: Any, tol: float) -> bool:
    return _close(a[0], b[0], tol) and _close(a[1], b[1], tol)


def _angle_close(a: float, b: float, tol: float = 1e-6) -> bool:
    return math.isclose((a - b + 180.0) % 360.0 - 180.0, 0.0, abs_tol=tol)


def _match(op: Any, entity: dict[str, Any], tol: float) -> bool:
    """Comprueba si una entidad DXF leída coincide con una operación de plan."""
    if isinstance(op, AddPolyline):
        return (
            entity.get("type") == "LWPOLYLINE"
            and entity.get("layer") == op.layer
            and bool(entity.get("closed")) == op.closed
            and len(entity.get("points", [])) == len(op.points)
            and all(_same_point(p, q, tol) for p, q in zip(entity.get("points", []), op.points))
        )
    if isinstance(op, AddText):
        return (
            entity.get("type") == "TEXT"
            and entity.get("layer") == op.layer
            and entity.get("text") == op.text
            and _same_point(entity.get("insert"), op.position, tol)
            and _close(entity.get("height", 0.0), op.height, tol)
        )
    if isinstance(op, InsertBlock):
        # rotation y scale son obligatorios en la entidad DXF: su ausencia
        # impide una coincidencia verificada (no se aceptan valores por defecto).
        if "rotation" not in entity or "scale" not in entity:
            return False
        return (
            entity.get("type") == "INSERT"
            and entity.get("layer") == op.layer
            and entity.get("name") == op.block_name
            and _same_point(entity.get("insert"), op.position, tol)
            and _angle_close(entity["rotation"], op.rotation_deg)
            and _close(entity["scale"], op.scale, 1e-9)
            and all(entity.get("attribs", {}).get(tag) == value for tag, value in op.attributes)
        )
    if isinstance(op, CopyBlock):
        # Copia crea un nuevo INSERT con nuevo handle; se verifica layer,
        # block_name, posición de destino, rotación 0 y escala 1 por defecto.
        if "rotation" not in entity or "scale" not in entity:
            return False
        return (
            entity.get("type") == "INSERT"
            and (not op.layer or entity.get("layer") == op.layer)
            and entity.get("name") == op.block_name
            and _same_point(entity.get("insert"), op.target, tol)
            and _angle_close(entity["rotation"], 0.0)
            and _close(entity["scale"], 1.0, 1e-9)
        )
    if isinstance(op, RotateBlock):
        # RotateBlock no crea entidad nueva: modifica un INSERT existente.
        return (
            entity.get("type") == "INSERT"
            and entity.get("name") == op.block_name
        )
    if isinstance(op, ModifyText):
        # Modifica un TEXT existente; se verifica handle, texto y campos opcionales.
        return (
            entity.get("type") == "TEXT"
            and entity.get("text") == op.text
            and (op.height is None or _close(entity.get("height", 0.0), op.height, tol))
            and (op.position is None or _same_point(entity.get("insert"), op.position, tol))
            and (
                op.rotation_deg is None
                or _angle_close(entity.get("rotation", 0.0), op.rotation_deg)
            )
        )
    if isinstance(op, ModifyMText):
        # Modifica un MTEXT existente; se verifica handle, texto y altura opcional.
        return (
            entity.get("type") == "MTEXT"
            and entity.get("text") == op.text
            and (op.height is None or _close(entity.get("height", 0.0), op.height, tol))
        )
    if isinstance(op, ModifyLine):
        # Modifica una LINE existente; se verifica handle y extremos modificados.
        if entity.get("type") != "LINE":
            return False
        p1 = entity.get("start")
        p2 = entity.get("end")
        if op.start is not None and not _same_point(p1, op.start, tol):
            return False
        return op.end is None or _same_point(p2, op.end, tol)
    if isinstance(op, ModifyLwPolyline):
        # Modifica una LWPOLYLINE existente; se verifica handle y vértices/cerrado.
        if entity.get("type") != "LWPOLYLINE":
            return False
        if op.points and (len(entity.get("points", [])) != len(op.points) or not all(
            _same_point(p, q, tol) for p, q in zip(entity.get("points", []), op.points)
        )):
            return False
        return op.closed is None or bool(entity.get("closed")) == op.closed
    if isinstance(op, AddDimension):
        axis = 1 if op.orientation == "horizontal" else 0
        expected_offset = op.p1[axis] + op.offset
        return (
            entity.get("type") == "DIMENSION"
            and entity.get("layer") == op.layer
            and _close(entity.get("measurement", 0.0), op.expected_measurement, tol)
            and "p1" in entity and "p2" in entity and "dimline" in entity
            and _same_point(entity["p1"], op.p1, tol)
            and _same_point(entity["p2"], op.p2, tol)
            and _close(entity["dimline"][axis], expected_offset, tol)
        )
    return False


def verify_plan(
    plan: Plan,
    before: DocumentInfo,
    after: DocumentInfo,
    *,
    tolerance_mm: float,
    base_hash_now: str | None = None,
) -> list[Check]:
    """Comprobaciones de un plan aplicado. `plan` puede estar en cualquier unidad."""
    norm = plan.normalized()
    checks: list[Check] = []
    if base_hash_now is not None:
        checks.append(
            Check(
                "integridad_base",
                base_hash_now == plan.expected_revision,
                "el hash del documento base no cambió" if base_hash_now == plan.expected_revision else "el documento base cambió",
            )
        )
    checks.append(
        Check("unidades", after.insunits == INSUNITS["mm"], f"INSUNITS={after.insunits}")
    )

    for op in norm.ops:
        if isinstance(op, CreateLayer):
            ok = op.name in after.layers and after.layers[op.name] == op.color and op.name not in before.layers
            checks.append(Check(f"capa:{op.name}", ok, "creada con el color pedido" if ok else "capa ausente o distinta"))

    before_handles = {e["handle"] for e in before.entities}
    new_entities = [e for e in after.entities if e["handle"] not in before_handles]
    used: set[int] = set()
    expected_new = 0
    for index, op in enumerate(norm.ops):
        if isinstance(op, (AddPolyline, AddText, InsertBlock, AddDimension, CopyBlock)):
            expected_new += 1
            found = next(
                (i for i, e in enumerate(new_entities) if i not in used and _match(op, e, tolerance_mm)), None
            )
            if found is not None and isinstance(op, CopyBlock):
                source = next((e for e in before.entities if e["handle"].upper() == op.handle.upper()), None)
                if source is None or new_entities[found].get("attribs") != source.get("attribs"):
                    found = None
            if found is not None:
                used.add(found)
            checks.append(
                Check(
                    f"op{index}:{op.kind}",
                    found is not None,
                    "geometría relecta coincide" if found is not None else "no hay entidad nueva que coincida",
                )
            )
        elif isinstance(op, DeleteEntity):
            gone = op.handle.upper() not in {e["handle"].upper() for e in after.entities}
            checks.append(Check(f"op{index}:delete_entity", gone, "handle eliminado" if gone else "el handle sigue presente"))

    # CAD-203: las operaciones incrementales conservan el handle; se valida
    # exactamente qué campos pueden cambiar, además de proteger los terceros.
    deleted_handles = {op.handle.upper() for op in norm.ops if isinstance(op, DeleteEntity)}
    before_by_handle = {str(e["handle"]).upper(): e for e in before.entities}
    after_by_handle = {str(e["handle"]).upper(): e for e in after.entities}
    expected_after: dict[str, dict[str, Any]] = {}
    incremental_errors: list[str] = []
    for op in norm.ops:
        if not isinstance(
            op,
            (
                MoveBlock,
                CopyBlock,
                RotateBlock,
                UpdateBlockAttributes,
                UpdateXData,
                ModifyText,
                ModifyMText,
                ModifyLine,
                ModifyLwPolyline,
            ),
        ):
            continue
        h = op.handle.upper()
        original = before_by_handle.get(h)
        expected_type = {
            ModifyText: "TEXT",
            ModifyMText: "MTEXT",
            ModifyLine: "LINE",
            ModifyLwPolyline: "LWPOLYLINE",
            UpdateXData: None,  # cualquier tipo: solo verifica persistencia y XDATA
        }.get(type(op), "INSERT")
        if original is None or (expected_type is not None and original.get("type") != expected_type):
            incremental_errors.append(f"{h}: identidad no coincide")
            continue
        expected = expected_after.setdefault(h, deepcopy(original))
        if isinstance(op, MoveBlock):
            if not _same_point(original.get("insert", ()), op.source, tolerance_mm):
                incremental_errors.append(f"{h}: origen no coincide")
            expected["insert"] = [float(op.target[0]), float(op.target[1])]
        elif isinstance(op, CopyBlock):
            # Copia no modifica el original: no hay cambio esperado en el handle fuente.
            pass
        elif isinstance(op, RotateBlock):
            expected["rotation"] = float(op.angle_deg)
        elif isinstance(op, UpdateBlockAttributes):
            if original.get("attribs") != dict(op.expected):
                incremental_errors.append(f"{h}: atributos iniciales no coinciden")
            expected["attribs"].update(dict(op.changes))
        elif isinstance(op, ModifyText):
            expected["text"] = op.text
            if op.height is not None:
                expected["height"] = op.height
            if op.position is not None:
                expected["insert"] = [float(op.position[0]), float(op.position[1])]
            if op.rotation_deg is not None:
                expected["rotation"] = float(op.rotation_deg)
        elif isinstance(op, ModifyMText):
            expected["text"] = op.text
            if op.height is not None:
                expected["height"] = op.height
        elif isinstance(op, ModifyLine):
            if op.start is not None:
                expected["start"] = [float(op.start[0]), float(op.start[1])]
            if op.end is not None:
                expected["end"] = [float(op.end[0]), float(op.end[1])]
        elif isinstance(op, ModifyLwPolyline):
            if op.points:
                expected["points"] = [[float(p[0]), float(p[1])] for p in op.points]
            if op.closed is not None:
                expected["closed"] = bool(op.closed)
        elif isinstance(op, UpdateXData):
            # Exact XDATA is verified by the backend hook on independently read DXF.
            pass

        if isinstance(op, (ModifyText, ModifyMText, ModifyLine, ModifyLwPolyline)) and op.layer:
            expected["layer"] = op.layer

    for h, expected in expected_after.items():
        observed = after_by_handle.get(h)
        if observed and "rotation" in expected and "rotation" in observed and _angle_close(observed["rotation"], expected["rotation"]):
            observed = {**observed, "rotation": expected["rotation"]}
        if observed != expected:
            incremental_errors.append(f"{h}: resultado distinto del solicitado")
    checks.append(Check(
        "ediciones_incrementales_correctas",
        not incremental_errors,
        "operaciones y handles conservados" if not incremental_errors else "; ".join(incremental_errors[:10]),
    ))
    protected = set(before_by_handle) - deleted_handles - set(expected_after)
    altered = [h for h in sorted(protected) if after_by_handle.get(h) != before_by_handle[h]]
    checks.append(Check(
        "entidades_ajenas_intactas", not altered,
        "sin alteraciones en las entidades protegidas" if not altered
        else "entidades ajenas modificadas o desaparecidas: " + ", ".join(altered[:10]),
    ))

    deleted = sum(isinstance(op, DeleteEntity) for op in norm.ops)
    checks.append(
        Check(
            "recuento_entidades",
            len(after.entities) == len(before.entities) + expected_new - deleted
            and len(new_entities) == expected_new,
            f"antes={len(before.entities)} después={len(after.entities)} esperadas_nuevas={expected_new} borradas={deleted}",
        )
    )
    return checks


def verify_result(
    adapter: CadAdapter,
    base: DocumentRef,
    plan: Plan,
    result: PlanResult,
    *,
    tolerance_mm: float,
) -> PlanResult:
    """Relee salida y base con el backend y rellena `result.checks`.

    Si la relectura falla o alguna comprobación no pasa, el estado deja de
    ser OK. Nunca se promueve un resultado a verificado sin comprobaciones.
    """
    if result.status is not PlanStatus.OK or not result.output_path:
        return result

    out_ref = adapter.open_document(Path(result.output_path))
    before = adapter.inspect_document(base)
    after = adapter.inspect_document(out_ref)
    result.checks = verify_plan(
        plan, before, after, tolerance_mm=tolerance_mm, base_hash_now=sha256_file(base.path)
    )
    additional = adapter.verification_checks(plan, base, out_ref)
    from autocad_agentico.services.identity_verification import needs_identity_check

    if needs_identity_check(plan) and not any(c.name == "identidades_xdata_exactas" for c in additional):
        additional.append(Check("identidades_xdata_exactas", False, "backend no verifico XDATA"))
    from autocad_agentico.services.native_layout import is_layout_plan

    if is_layout_plan(plan) and not any(c.name == "layout_exact" for c in additional):
        additional.append(Check("layout_exact", False, "backend did not independently verify layout"))
    result.checks.extend(additional)
    result.revision_after = out_ref.sha256
    if not all(c.passed for c in result.checks):
        result.status = PlanStatus.FAILED
        result.error_code = "VALIDATION_FAILED"
        result.message = "la relectura no coincide con el plan: " + "; ".join(
            c.name for c in result.checks if not c.passed
        )
    return result
