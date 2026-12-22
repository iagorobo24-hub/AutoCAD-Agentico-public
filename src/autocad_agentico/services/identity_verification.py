"""Independent ordered XDATA verification on the actual saved drawing.

This module is read-only and is called by the existing backend verification hook.
"""

from __future__ import annotations

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.operations import (
    AddText,
    CopyBlock,
    DeleteEntity,
    InsertBlock,
    UpdateBlockAttributes,
    UpdateXData,
)
from autocad_agentico.contracts.results import Check

GRAPH = "AGCAD_ESQ_GRAPH"
LOGICAL = "AGCAD_ESQ_ID"
PHYSICAL = "AGCAD_PANEL_ID"


def _value(v):
    if isinstance(v, (str, int, float, bytes)):
        return v
    return tuple(v)


def tags_for(entity, appid):
    if not entity.has_xdata(appid):
        return None
    return tuple((tag.code, _value(tag.value)) for tag in entity.get_xdata(appid))


def _entities(drawing):
    entities = {}
    for layout in drawing.layouts:
        for entity in layout:
            entities[entity.dxf.handle.upper()] = entity
            if entity.dxftype() == "INSERT":
                for child in entity.attribs:
                    entities[child.dxf.handle.upper()] = child
    return entities


def _metadata(entity):
    if entity.xdata is None:
        return {}
    return {app.upper(): tags_for(entity, app) for app in entity.xdata.data}


def needs_identity_check(plan):
    return any(isinstance(op, (UpdateXData, CopyBlock, DeleteEntity, UpdateBlockAttributes)) or getattr(op, "graphic_uuid", "") for op in plan.ops)


def _unique_marks(metadata):
    graph, logical, physical = set(), set(), set()
    for apps in metadata.values():
        g = apps.get(GRAPH)
        if g:
            if len(g) != 2 or any(c != 1000 for c, _ in g) or g[0][1] in graph:
                return False
            graph.add(g[0][1])
        for code, value in apps.get(LOGICAL, ()):
            if code != 1000 or value in logical:
                return False
            logical.add(value)
        p = apps.get(PHYSICAL)
        if p is not None:
            from autocad_agentico.contracts.panel_identity import validate_stamp
            try:
                validate_stamp(p)
            except (CadError, ValueError, TypeError):
                return False
            uid = p[1][1]
            if uid in physical:
                return False
            physical.add(uid)
    return not (graph & logical or physical & (graph | logical))


def _marks(op):
    out = {GRAPH: ((1000, op.graphic_uuid), (1000, op.role))}
    logical = getattr(op, "logical_uuids", ())
    if logical:
        out[LOGICAL] = tuple((1000, v) for v in logical)
    return out


def _children(entity):
    return {a.dxf.tag: a for a in entity.attribs} if entity.dxftype() == "INSERT" else {}


def _check_delete(op, entity):
    if entity is None:
        raise CadError(CadErrorCode.DOCUMENT_CHANGED, "baja inexistente")
    children = _children(entity)
    apps = _metadata(entity)
    if op.graphic_uuid:
        valid = apps == _marks(op) and set(children) == set(dict(op.attribute_uuids))
        for tag, uid in op.attribute_uuids:
            valid = (
                valid
                and tag in children
                and _metadata(children[tag]) == {GRAPH: ((1000, uid), (1000, "attribute:" + tag))}
            )
    else:
        valid = not any(
            GRAPH in _metadata(e) or LOGICAL in _metadata(e) for e in (entity, *children.values())
        )
    if not valid:
        raise CadError(
            CadErrorCode.DOCUMENT_CHANGED,
            "baja con identidad/atributos o XDATA ajeno no autorizado",
        )


def preflight_identities(plan, drawing):
    entities = _entities(drawing)
    metadata = {h: _metadata(e) for h, e in entities.items()}
    if not _unique_marks(metadata):
        raise CadError(CadErrorCode.VALIDATION_FAILED, "identidades base duplicadas")
    graph_ever = {apps[GRAPH][0][1] for apps in metadata.values() if GRAPH in apps}
    logical_ever = {v for apps in metadata.values() for c, v in apps.get(LOGICAL, ()) if c == 1000}
    logical_active = set(logical_ever)
    physical_ever = {apps[PHYSICAL][1][1] for apps in metadata.values() if PHYSICAL in apps}
    touched = set()
    deleted = set()

    def claim(values):
        ids = set(values)
        if ids.intersection(graph_ever | logical_active | physical_ever):
            raise CadError(CadErrorCode.VALIDATION_FAILED, "UUID logico en uso")
        logical_active.update(ids)
        logical_ever.update(ids)

    for op in plan.ops:
        handle = getattr(op, "handle", "").upper()
        if handle in deleted:
            raise CadError(CadErrorCode.VALIDATION_FAILED, "operacion sobre entidad retirada")
        if isinstance(op, (CopyBlock, DeleteEntity, UpdateBlockAttributes)) and PHYSICAL in metadata.get(handle, {}):
            raise CadError(CadErrorCode.VALIDATION_FAILED, "operacion generica sobre aparato con identidad fisica")
        if isinstance(op, UpdateXData) and op.appid == PHYSICAL:
            entity = entities.get(handle)
            if entity is None or entity.dxftype() != "INSERT" or entity.dxf.layer != "CUADRO_COMP":
                raise CadError(CadErrorCode.VALIDATION_FAILED, "identidad fisica exige INSERT de cuadro")
            attrs = {a.dxf.tag: a.dxf.text for a in entity.attribs}
            values = tuple(v for _, v in op.target_xdata)
            if (metadata[handle].get(PHYSICAL) is not None or
                tuple(attrs.get(k) for k in ("TAG", "FABRICANTE", "REF", "ASSET_REV")) != values[2:6] or
                values[1] in (physical_ever | graph_ever | logical_ever)):
                raise CadError(CadErrorCode.VALIDATION_FAILED, "identidad fisica duplicada o incoherente")
            physical_ever.add(values[1])
            metadata[handle][PHYSICAL] = op.target_xdata
            touched.add(handle)
        if isinstance(op, DeleteEntity):
            if handle in touched:
                raise CadError(
                    CadErrorCode.VALIDATION_FAILED,
                    "baja exige estado base sin otras mutaciones de identidad",
                )
            _check_delete(op, entities.get(handle))
            logical_active.difference_update(v for _, v in metadata[handle].get(LOGICAL, ()))
            deleted.add(handle)
        elif isinstance(op, (AddText, InsertBlock)) and op.graphic_uuid:
            graph_ids = {op.graphic_uuid, *(v for _, v in getattr(op, "attribute_uuids", ()))}
            if graph_ids.intersection(graph_ever | logical_ever | physical_ever):
                raise CadError(CadErrorCode.VALIDATION_FAILED, "UUID grafico de alta reutilizado")
            graph_ever.update(graph_ids)
            claim(getattr(op, "logical_uuids", ()))
            if isinstance(op, InsertBlock):
                if op.block_name not in drawing.blocks:
                    raise CadError(CadErrorCode.VALIDATION_FAILED, "bloque de alta inexistente")
                defs = list(drawing.blocks[op.block_name].query("ATTDEF"))
                if (
                    len(defs) != len(op.attributes)
                    or {a.dxf.tag for a in defs} != set(dict(op.attributes))
                    or any(a.is_const for a in defs)
                ):
                    raise CadError(
                        CadErrorCode.VALIDATION_FAILED, "ATTDEF no coincide con alta marcada"
                    )
        elif isinstance(op, UpdateXData) and op.appid == LOGICAL:
            if handle not in metadata or metadata[handle].get(LOGICAL) != op.expected_xdata:
                raise CadError(CadErrorCode.DOCUMENT_CHANGED, "estado logico anterior distinto")
            previous = {v for _, v in (op.expected_xdata or ())}
            target = {v for _, v in (op.target_xdata or ())}
            logical_active.difference_update(previous - target)
            claim(target - previous)
            if op.target_xdata is None:
                metadata[handle].pop(LOGICAL, None)
            else:
                metadata[handle][LOGICAL] = op.target_xdata
            touched.add(handle)


def verify_identities(plan, before, after):
    """Exact order, code, value and all APPIDs for every retained parent/child."""
    old, new = _entities(before), _entities(after)
    expected = {h: _metadata(e) for h, e in old.items()}
    problems = []
    try:
        preflight_identities(plan, before)
    except CadError as exc:
        problems.append(str(exc))
    expected_additions = {}
    for op in plan.normalized().ops:
        if isinstance(op, UpdateXData):
            h = op.handle.upper()
            if h not in expected or expected[h].get(op.appid) != op.expected_xdata:
                problems.append(f"{h}: XDATA anterior distinto")
                continue
            if op.target_xdata is None:
                expected[h].pop(op.appid, None)
            else:
                expected[h][op.appid] = op.target_xdata
        elif isinstance(op, (AddText, InsertBlock)) and op.graphic_uuid:
            expected_additions[op.graphic_uuid] = op
        elif isinstance(op, DeleteEntity):
            h = op.handle.upper()
            entity = old.get(h)
            expected.pop(h, None)
            if entity is not None and entity.dxftype() == "INSERT":
                for child in entity.attribs:
                    expected.pop(child.dxf.handle.upper(), None)
    actual = {h: _metadata(e) for h, e in new.items()}
    for h, apps in expected.items():
        if actual.get(h) != apps:
            problems.append(f"{h}: XDATA ajeno/objetivo distinto o entidad ausente")
    marked_new = {
        apps[GRAPH][0][1]: h
        for h, apps in actual.items()
        if h not in old and len(apps.get(GRAPH, ())) == 2
    }
    consumed = set()
    for uid, op in expected_additions.items():
        h = marked_new.get(uid)
        if h is None or actual[h] != _marks(op):
            problems.append(f"{uid}: falta alta marcada")
            continue
        consumed.add(uid)
        entity = new[h]
        if isinstance(op, InsertBlock):
            children = _children(entity)
            if (
                entity.dxftype() != "INSERT"
                or entity.dxf.name != op.block_name
                or set(children) != set(dict(op.attribute_uuids))
            ):
                problems.append(f"{uid}: hijos o bloque incorrectos")
                continue
            for tag, child_uid in op.attribute_uuids:
                child = children[tag]
                consumed.add(child_uid)
                if (
                    child.dxf.handle.upper() in old
                    or _metadata(child) != {GRAPH: ((1000, child_uid), (1000, "attribute:" + tag))}
                    or child.dxf.text != dict(op.attributes)[tag]
                ):
                    problems.append(f"{uid}:{tag}: marca/valor incorrecto")
        elif (
            entity.dxftype() != "TEXT"
            or entity.get_align_enum().name != op.alignment
            or entity.dxf.style != (op.style or "Standard")
            or abs(entity.dxf.rotation - op.rotation_deg) > 1e-6
        ):
            problems.append(f"{uid}: geometria TEXT incorrecta")
    if set(marked_new) != consumed:
        problems.append("altas marcadas no previstas")
    if not _unique_marks(actual):
        problems.append("identidades duplicadas o en conflicto")
    for h in set(old) - set(expected):
        if h in new:
            problems.append(f"{h}: identidad retirada aun presente")
    return [
        Check(
            "identidades_xdata_exactas",
            not problems,
            "; ".join(problems[:12])
            if problems
            else "pares ordenados y todos los APPIDs conservados",
        )
    ]
