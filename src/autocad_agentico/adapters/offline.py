"""Adaptador offline DXF (F2-02) con ezdxf como dependencia opcional.

Si ezdxf no está instalado, el constructor lanza CadError(CAPABILITY_UNSUPPORTED):
nunca un fallo de importación disfrazado. No da estado de aceptación AutoCAD:
un DXF relecto no equivale a un DWG verificado en AutoCAD (regla de public documentation).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from autocad_agentico.adapters.base import CadAdapter, CadCapabilities, DocumentInfo, DocumentRef
from autocad_agentico.contracts.errors import CadError, CadErrorCode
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
    validate_plan,
)
from autocad_agentico.contracts.results import PlanResult, PlanStatus
from autocad_agentico.contracts.units import check_document_units
from autocad_agentico.hashing import sha256_file
from autocad_agentico.services.cad_xdata import APPID, encode

try:  # dependencia opcional (extra [cad])
    import ezdxf
except ImportError:  # pragma: no cover - entorno sin ezdxf
    ezdxf = None


def _sha256(path: Path) -> str:  # compatibilidad con módulos que ya lo importaban
    return sha256_file(path)


class OfflineAdapter(CadAdapter):
    """Backend DXF headless para fixtures sintéticos y pruebas."""

    def __init__(self) -> None:
        self._info_cache: dict[tuple[str, str], DocumentInfo] = {}
        if ezdxf is None:
            raise CadError(
                CadErrorCode.CAPABILITY_UNSUPPORTED,
                "ezdxf no está instalado (instala el extra [cad])",
            )

    def capabilities(self) -> CadCapabilities:
        return CadCapabilities(read_dxf=True, edit_copy=True, blocks=True, dimensions=True, texts=True, lines=True, polylines=True, save_dwg=False, xdata=True)

    def open_document(self, path: Path, read_only: bool = True) -> DocumentRef:
        path = Path(path)
        if not path.exists():
            raise CadError(CadErrorCode.CAD_NOT_AVAILABLE, f"No existe {path}")
        if path.suffix.lower() != ".dxf":
            raise CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, "offline solo abre DXF; los DWG exigen AutoCAD")
        return DocumentRef(path=path, sha256=sha256_file(path))

    def query_entities(self, doc: DocumentRef, layer: str | None = None) -> list[dict[str, Any]]:
        entities = self.inspect_document(doc).entities
        return [e for e in entities if layer is None or e["layer"] == layer]

    def inspect_document(self, doc: DocumentRef) -> DocumentInfo:
        key = (str(Path(doc.path).resolve()), sha256_file(Path(doc.path)))  # el contenido manda, no la ruta
        if key not in self._info_cache:
            self._info_cache[key] = self._read_info(doc)
        return self._info_cache[key]

    def _read_info(self, doc: DocumentRef) -> DocumentInfo:
        drawing = ezdxf.readfile(doc.path)
        return DocumentInfo(
            insunits=drawing.header.get("$INSUNITS"),
            layers={layer.dxf.name: layer.dxf.color for layer in drawing.layers},
            blocks=[b.name for b in drawing.blocks if not b.name.startswith("*")],
            entities=[_describe(e) for e in drawing.modelspace()],
            resources=_resources(drawing, Path(doc.path)),
        )

    def apply_plan(self, doc: DocumentRef, plan: Plan, output: Path) -> PlanResult:
        if doc.sha256 is None or sha256_file(doc.path) != doc.sha256:
            raise CadError(CadErrorCode.DOCUMENT_CHANGED, "el documento cambió desde que se abrió")
        if plan.expected_revision != doc.sha256:
            raise CadError(CadErrorCode.DOCUMENT_CHANGED, "la revisión esperada no coincide con el documento base")
        if output.exists() or output.resolve() == doc.path.resolve():
            raise CadError(CadErrorCode.VALIDATION_FAILED, "la salida debe ser un fichero nuevo; no se sobrescribe")
        if output.suffix.lower() != ".dxf":
            raise CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, "offline solo guarda DXF")

        drawing = ezdxf.readfile(doc.path)
        check_document_units(drawing.header.get("$INSUNITS"))
        validate_plan(plan, self.capabilities(), existing_layers={la.dxf.name for la in drawing.layers})
        norm = plan.normalized()
        from autocad_agentico.services.identity_verification import (
            needs_identity_check,
            preflight_identities,
        )

        if needs_identity_check(plan) or any(isinstance(op, DeleteEntity) for op in plan.ops):
            preflight_identities(plan, drawing)

        handles: list[str] = []
        msp = drawing.modelspace()
        for op in norm.ops:
            entity = _apply(drawing, msp, op)
            if entity is not None:
                handles.append(entity.dxf.handle)
        output.parent.mkdir(parents=True, exist_ok=True)
        drawing.saveas(output)
        return PlanResult(
            status=PlanStatus.OK,  # sin comprobaciones: aún no verificado (ver services.verify)
            backend=self.name(),
            request_id=plan.request_id,
            document_id=plan.document_id,
            revision_before=doc.sha256,
            output_path=str(output),
            handles_affected=handles,
        )

    def verification_checks(self, plan, base, output):
        from autocad_agentico.services.identity_verification import (
            needs_identity_check,
            verify_identities,
        )

        if not needs_identity_check(plan):
            return []
        return verify_identities(plan, ezdxf.readfile(base.path), ezdxf.readfile(output.path))

    def save_as(self, doc: DocumentRef, path: Path) -> DocumentRef:
        raise CadError(
            CadErrorCode.CAPABILITY_UNSUPPORTED,
            "offline no guarda DWG; el guardado DWG exige AutoCAD (verificado en vivo)",
        )

    def plot_pdf(self, doc: DocumentRef, output: Path) -> Path:
        raise CadError(
            CadErrorCode.CAPABILITY_UNSUPPORTED,
            "offline no traza PDF; el trazado nativo exige AutoCAD",
        )


def _set_marks(drawing, entity, op):
    from autocad_agentico.services.identity_verification import _marks

    for app, tags in _marks(op).items():
        if app not in drawing.appids:
            drawing.appids.new(app)
        entity.set_xdata(app, tags)


def _apply(drawing: Any, msp: Any, op: Any) -> Any:
    if isinstance(op, CreateLayer):
        if drawing.layers.has_entry(op.name):
            raise CadError(CadErrorCode.VALIDATION_FAILED, f"la capa {op.name!r} ya existe")
        drawing.layers.add(op.name, color=op.color)
        return None
    if isinstance(op, AddPolyline):
        return msp.add_lwpolyline(list(op.points), close=op.closed, dxfattribs={"layer": op.layer})
    if isinstance(op, AddText):
        text = msp.add_text(op.text, height=op.height, dxfattribs={"layer": op.layer})
        if op.graphic_uuid:
            from ezdxf.enums import TextEntityAlignment

            if (op.style or "Standard") not in drawing.styles:
                raise CadError(CadErrorCode.VALIDATION_FAILED, "estilo TEXT inexistente")
            text.dxf.style = op.style or "Standard"
            text.dxf.rotation = op.rotation_deg
            text.set_placement(op.position, align=TextEntityAlignment[op.alignment])
            _set_marks(drawing, text, op)
        else:
            text.set_placement(op.position)
        return text
    if isinstance(op, InsertBlock):
        if op.block_name not in drawing.blocks:
            raise CadError(CadErrorCode.VALIDATION_FAILED, f"el bloque {op.block_name!r} no está definido en el documento")
        defined = {a.dxf.tag for a in drawing.blocks.get(op.block_name).query("ATTDEF")}
        unknown = {tag for tag, _ in op.attributes} - defined
        if unknown:
            raise CadError(CadErrorCode.VALIDATION_FAILED, f"el bloque no define los atributos {sorted(unknown)}")
        ref = msp.add_blockref(
            op.block_name,
            op.position,
            dxfattribs={
                "layer": op.layer,
                "rotation": op.rotation_deg,
                "xscale": op.scale,
                "yscale": op.scale,
                "zscale": op.scale,
            },
        )
        ref.add_auto_attribs(dict(op.attributes))
        if op.graphic_uuid:
            _set_marks(drawing, ref, op)
            for child in ref.attribs:
                child.set_xdata("AGCAD_ESQ_GRAPH", [(1000, dict(op.attribute_uuids)[child.dxf.tag]), (1000, "attribute:" + child.dxf.tag)])
        if op.provenance_tag:
            if not drawing.appids.has_entry(APPID):
                drawing.appids.new(APPID)
            ref.set_xdata(APPID, [(1000, encode(op.provenance_tag))])
        return ref
    if isinstance(op, AddDimension):
        style = "EZDXF" if "EZDXF" in drawing.dimstyles else "Standard"
        if op.orientation == "horizontal":
            base, angle = ((op.p1[0] + op.p2[0]) / 2.0, op.p1[1] + op.offset), 0
        else:
            base, angle = (op.p1[0] + op.offset, (op.p1[1] + op.p2[1]) / 2.0), 90
        dim = msp.add_linear_dim(
            base=base,
            p1=op.p1,
            p2=op.p2,
            angle=angle,
            dimstyle=style,
            override={
                "dimlfac": 1.0,
                "dimtxt": op.text_height,
                "dimasz": op.arrow_size,
                "dimexe": op.extension_gap,
                "dimexo": op.extension_gap,
            },
            dxfattribs={"layer": op.layer},
        )
        dim.render()
        return dim.dimension
    if isinstance(op, (MoveBlock, CopyBlock, RotateBlock, UpdateBlockAttributes)):
        entity = drawing.entitydb.get(op.handle.upper())
        if entity is None or entity.dxf.owner != msp.layout_key or entity.dxftype() != "INSERT":
            raise CadError(CadErrorCode.VALIDATION_FAILED, "handle no identifica INSERT en modelo")
        if entity.dxf.name != op.block_name:
            raise CadError(CadErrorCode.DOCUMENT_CHANGED, "bloque distinto del esperado")
        if isinstance(op, MoveBlock):
            current = (float(entity.dxf.insert.x), float(entity.dxf.insert.y))
            if any(abs(a - b) > 1e-6 for a, b in zip(current, op.source)):
                raise CadError(CadErrorCode.DOCUMENT_CHANGED, "posición distinta de la esperada")
            entity.translate(op.target[0] - current[0], op.target[1] - current[1], 0)
        elif isinstance(op, UpdateBlockAttributes):
            current_attrs = {a.dxf.tag: a for a in entity.attribs}
            if set(current_attrs) != set(dict(op.expected)) or any(
                current_attrs[k].dxf.text != v for k, v in op.expected
            ):
                raise CadError(CadErrorCode.DOCUMENT_CHANGED, "atributos distintos de los esperados")
            for key, value in op.changes:
                current_attrs[key].dxf.text = value
        elif isinstance(op, CopyBlock):
            _require_planar(entity)
            current = (float(entity.dxf.insert.x), float(entity.dxf.insert.y))
            if any(abs(a - b) > 1e-6 for a, b in zip(current, op.source)):
                raise CadError(CadErrorCode.DOCUMENT_CHANGED, "posicion distinta de la esperada")
            if abs(entity.dxf.rotation) > 1e-6 or any(
                abs(v - 1) > 1e-6 for v in (entity.dxf.xscale, entity.dxf.yscale, entity.dxf.zscale)
            ):
                raise CadError(CadErrorCode.VALIDATION_FAILED, "INSERT no apto para copia normalizada")
            if any(e.has_xdata(app) for e in (entity, *entity.attribs)
                   for app in ("AGCAD_CAD", "AGCAD_ESQ_GRAPH", "AGCAD_ESQ_ID")):
                raise CadError(CadErrorCode.VALIDATION_FAILED, "INSERT o atributo con identidad no copiable")
            ref = entity.copy()
            msp.add_entity(ref)
            ref.translate(op.target[0] - current[0], op.target[1] - current[1], 0)
            if op.layer:
                ref.dxf.layer = op.layer
            return ref
        elif isinstance(op, RotateBlock):
            from math import radians

            from ezdxf.math import Matrix44

            _require_planar(entity)
            x, y, z = entity.dxf.insert
            delta = radians(op.angle_deg - entity.dxf.rotation)
            entity.transform(Matrix44.chain(Matrix44.translate(-x, -y, -z),
                                           Matrix44.z_rotate(delta), Matrix44.translate(x, y, z)))
        return entity
    if isinstance(op, DeleteEntity):
        entity = drawing.entitydb.get(op.handle.upper())
        if entity is None or entity.dxf.owner != msp.layout_key:
            raise CadError(CadErrorCode.VALIDATION_FAILED, f"el handle {op.handle} no es una entidad del modelo")
        msp.delete_entity(entity)
        return None
    if isinstance(op, UpdateXData):
        return _update_xdata_entity(drawing, msp, op)
    if isinstance(op, (ModifyText, ModifyMText, ModifyLine, ModifyLwPolyline)):
        entity = drawing.entitydb.get(op.handle.upper())
        if entity is None or entity.dxf.owner != msp.layout_key:
            raise CadError(CadErrorCode.VALIDATION_FAILED, f"el handle {op.handle} no es una entidad del modelo")
        if isinstance(op, ModifyText):
            if entity.dxftype() != "TEXT":
                raise CadError(CadErrorCode.VALIDATION_FAILED, f"el handle {op.handle} no es una entidad TEXT")
            _modify_text_entity(entity, op)
        elif isinstance(op, ModifyMText):
            if entity.dxftype() != "MTEXT":
                raise CadError(CadErrorCode.VALIDATION_FAILED, f"el handle {op.handle} no es una entidad MTEXT")
            _modify_mtext_entity(entity, op)
        elif isinstance(op, ModifyLine):
            if entity.dxftype() != "LINE":
                raise CadError(CadErrorCode.VALIDATION_FAILED, f"el handle {op.handle} no es una entidad LINE")
            _modify_line_entity(entity, op)
        else:  # ModifyLwPolyline
            if entity.dxftype() != "LWPOLYLINE":
                raise CadError(CadErrorCode.VALIDATION_FAILED, f"el handle {op.handle} no es una entidad LWPOLYLINE")
            _modify_lwpolyline_entity(entity, op)
        return entity
    raise CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, f"operación sin implementar: {op.kind}")


def _require_planar(entity):
    if tuple(entity.dxf.get("extrusion", (0, 0, 1))) != (0, 0, 1):
        raise CadError(CadErrorCode.VALIDATION_FAILED, "extrusion no soportada por contrato 2D")
    for key in ("insert", "align_point", "start", "end"):
        if entity.dxf.is_supported(key) and entity.dxf.hasattr(key) and abs(entity.dxf.get(key)[2]) > 1e-6:
            raise CadError(CadErrorCode.VALIDATION_FAILED, "coordenada Z fuera de contrato 2D")
    if entity.dxftype() == "LWPOLYLINE" and abs(entity.dxf.elevation) > 1e-6:
        raise CadError(CadErrorCode.VALIDATION_FAILED, "elevacion fuera de contrato 2D")



def _modify_text_entity(entity: Any, op: ModifyText) -> Any:
    """Modifica una entidad TEXT existente sin recrearla."""
    if entity.dxftype() != "TEXT":
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"el handle {op.handle} no es una entidad TEXT",
        )
    _require_planar(entity)
    if entity.dxf.halign in (3, 5):
        raise CadError(CadErrorCode.VALIDATION_FAILED, "TEXT FIT/ALIGNED no soportado")
    if op.text is not None:
        entity.dxf.text = op.text
    if op.height is not None:
        entity.dxf.height = op.height
    if op.position is not None:
        point = (float(op.position[0]), float(op.position[1]), 0.0)
        if entity.dxf.halign or entity.dxf.valign:
            entity.dxf.align_point = point
        else:
            entity.dxf.insert = point
    if op.rotation_deg is not None:
        entity.dxf.rotation = float(op.rotation_deg)
    if op.layer:
        entity.dxf.layer = op.layer
    return entity


def _modify_mtext_entity(entity: Any, op: ModifyMText) -> Any:
    """Modifica una entidad MTEXT existente sin recrearla."""
    if entity.dxftype() != "MTEXT":
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"el handle {op.handle} no es una entidad MTEXT",
        )
    _require_planar(entity)
    if len(entity.text.encode('utf-8')) > 250:
        raise CadError(CadErrorCode.VALIDATION_FAILED, "MTEXT largo no soportado")
    if op.text is not None:
        entity.text = op.text
    if op.height is not None:
        entity.dxf.char_height = op.height
    if op.layer:
        entity.dxf.layer = op.layer
    return entity


def _modify_line_entity(entity: Any, op: ModifyLine) -> Any:
    """Modifica una entidad LINE existente cambiando sus extremos."""
    if entity.dxftype() != "LINE":
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"el handle {op.handle} no es una entidad LINE",
        )
    _require_planar(entity)
    if op.start is not None:
        entity.dxf.start = (float(op.start[0]), float(op.start[1]), 0.0)
    if op.end is not None:
        entity.dxf.end = (float(op.end[0]), float(op.end[1]), 0.0)
    if op.layer:
        entity.dxf.layer = op.layer
    return entity


def _modify_lwpolyline_entity(entity: Any, op: ModifyLwPolyline) -> Any:
    """Modifica una entidad LWPOLYLINE existente cambiando sus vértices."""
    if entity.dxftype() != "LWPOLYLINE":
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"el handle {op.handle} no es una entidad LWPOLYLINE",
        )
    _require_planar(entity)
    if op.points:
        old = list(entity.get_points("xyseb"))
        if len(old) != len(op.points):
            raise CadError(CadErrorCode.VALIDATION_FAILED, "cardinalidad de polilinea distinta")
        entity.set_points([(x, y, *previous[2:]) for (x, y), previous in zip(op.points, old)], format="xyseb")
    if op.closed is not None:
        entity.closed = bool(op.closed)
    if op.layer:
        entity.dxf.layer = op.layer
    return entity


def _update_xdata_entity(drawing: Any, msp: Any, op: UpdateXData) -> Any:
    from autocad_agentico.services.identity_verification import tags_for

    entity = drawing.entitydb.get(op.handle.upper())
    if entity is None or entity.dxf.owner != msp.layout_key:
        raise CadError(CadErrorCode.VALIDATION_FAILED, "handle XDATA fuera de Model")
    if tags_for(entity, op.appid) != op.expected_xdata:
        raise CadError(CadErrorCode.DOCUMENT_CHANGED, "estado XDATA anterior distinto")
    if op.target_xdata is None:
        entity.discard_xdata(op.appid)
    else:
        if op.appid not in drawing.appids:
            drawing.appids.new(op.appid)
        entity.set_xdata(op.appid, op.target_xdata)
    if tags_for(entity, op.appid) != op.target_xdata:
        raise CadError(CadErrorCode.VALIDATION_FAILED, "estado XDATA final distinto")
    return entity



def _resources(drawing: Any, path: Path) -> dict[str, Any]:
    """Xrefs (la ruta se resuelve desde la carpeta del documento) y estilos. El DXF no dice si una fuente existe."""
    xrefs = []
    for block in drawing.blocks:
        record = getattr(block, "block_record", None)
        if record is not None and getattr(record, "is_xref", False):
            raw = str(block.block.dxf.get("xref_path", ""))
            target = Path(raw) if Path(raw).is_absolute() else path.parent / raw
            xrefs.append({"name": block.name, "path": raw, "found": target.exists()})
    return {
        "xrefs": xrefs,
        "text_styles": [{"name": s.dxf.name, "font": str(s.dxf.get("font", "")), "found": None} for s in drawing.styles],
        "dimstyles": [s.dxf.name for s in drawing.dimstyles],
    }


def _pt(value: Any) -> list[float]:
    return [float(value[0]), float(value[1])]


def _describe(entity: Any) -> dict[str, Any]:
    kind = entity.dxftype()
    data: dict[str, Any] = {"handle": entity.dxf.handle, "type": kind, "layer": entity.dxf.layer}
    if kind == "LWPOLYLINE":
        data["points"] = [_pt(p) for p in entity.get_points("xy")]
        data["closed"] = bool(entity.closed)
    elif kind == "TEXT":
        data.update(
            text=entity.dxf.text,
            insert=_pt(entity.dxf.align_point if entity.dxf.halign or entity.dxf.valign else entity.dxf.insert),
            height=float(entity.dxf.height),
            style=str(entity.dxf.get("style", "Standard")),
            rotation=float(entity.dxf.rotation),
        )
    elif kind == "MTEXT":
        data.update(text=entity.text, insert=_pt(entity.dxf.insert),
                    height=float(entity.dxf.char_height), style=str(entity.dxf.style))
    elif kind == "LINE":
        data.update(start=_pt(entity.dxf.start), end=_pt(entity.dxf.end))
    elif kind == "INSERT":
        if entity.has_xdata(APPID):
            values = [entry.value for entry in entity.get_xdata(APPID) if entry.code == 1000]
            data["cad_id"] = values[0] if len(values) == 1 else "__INVALID_XDATA__"
        data.update(
            name=entity.dxf.name,
            insert=_pt(entity.dxf.insert),
            rotation=float(entity.dxf.get("rotation", 0.0)),
            scale=float(entity.dxf.get("xscale", 1.0)),
            attribs={a.dxf.tag: a.dxf.text for a in entity.attribs},
        )
    elif kind == "DIMENSION":
        data["measurement"] = float(entity.get_measurement())
        data["style"] = str(entity.dxf.get("dimstyle", "Standard"))
        if entity.dxf.hasattr("defpoint2") and entity.dxf.hasattr("defpoint3"):
            data["p1"] = _pt(entity.dxf.defpoint2)
            data["p2"] = _pt(entity.dxf.defpoint3)
        if entity.dxf.hasattr("defpoint"):
            data["dimline"] = _pt(entity.dxf.defpoint)
    return data


class DelayedOfflineAdapter(OfflineAdapter):
    """Solo ensayos del operador: offline DXF con una espera artificial antes de cada lectura o plan.

    Sirve para probar los trabajos largos del servidor MCP (ADR-013) sin AutoCAD. Se declara en la
    configuración del operador (`simulated_delay_s`), nunca desde un argumento del agente, y no es
    evidencia de rendimiento ni de funcionamiento CAD.
    """

    long_running = True

    def __init__(self, delay_s: float) -> None:
        super().__init__()
        self.delay_s = delay_s

    def query_entities(self, doc: DocumentRef, layer: str | None = None) -> list[dict[str, Any]]:
        time.sleep(self.delay_s)
        return super().query_entities(doc, layer)

    def inspect_document(self, doc: DocumentRef) -> DocumentInfo:
        time.sleep(self.delay_s)
        return super().inspect_document(doc)

    def apply_plan(self, doc: DocumentRef, plan: Plan, output: Path) -> PlanResult:
        time.sleep(self.delay_s)
        return super().apply_plan(doc, plan, output)
