"""BOR-01: contraste de bornas y accesorios declarados contra datos eléctricos.

No homologa referencias comerciales ni certifica montaje: fichas, origen y revisión
deben ser proporcionados explícitamente por un técnico o catálogo verificado.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from autocad_agentico.contracts.connections import CONDUCTOR_TYPES, ElectricalSpec, spec_from_dict
from autocad_agentico.contracts.errors import CadError, CadErrorCode

KINDS = {"paso", "pe"}
ACCESSORIES = {"tope", "puente", "separador", "marcador"}


def _fail(msg: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, msg)


def _obj(value, keys, label):
    if not isinstance(value, dict) or set(value) - set(keys):
        raise _fail(f"{label}: objeto inválido o campos desconocidos")
    return value


def _text(data, key):
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        raise _fail(f"{key}: texto no vacío obligatorio")
    return val.strip()


def _num(data, key, *, zero=False):
    val = data.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0 or (val == 0 and not zero):
        raise _fail(f"{key}: valor numérico {'no negativo' if zero else 'positivo'} obligatorio")
    return float(val)


def _count(data, key):
    val = data.get(key)
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise _fail(f"{key}: entero no negativo obligatorio")
    return val


def _list(data, key, maximum=400):
    val = data.get(key)
    if not isinstance(val, list) or len(val) > maximum:
        raise _fail(f"{key}: lista de máximo {maximum} elementos")
    return val


@dataclass(frozen=True)
class TerminalAssembly:
    strips: tuple[str, ...]
    terminal_connections: tuple[str, ...]
    assignments: tuple[dict, ...]
    products: tuple[dict, ...]
    accessories: tuple[dict, ...]
    source: str
    revision: str


def terminal_assembly_from_dict(raw: object) -> TerminalAssembly:
    d = _obj(raw, {"strips", "terminal_connections", "assignments", "products",
                   "accessories", "source", "revision"}, "bornero")
    strips = tuple(_text({"id": v}, "id") for v in _list(d, "strips", 100))
    conns = tuple(_text({"id": v}, "id") for v in _list(d, "terminal_connections"))
    if not strips or not conns or len(set(strips)) != len(strips) or len(set(conns)) != len(conns):
        raise _fail("regletas y conexiones obligatorias, sin duplicados")
    products = []
    known = set()
    for row in _list(d, "products"):
        p = _obj(row, {"manufacturer", "reference", "kind", "section_min_mm2",
                       "section_max_mm2", "max_current_a", "max_voltage_v",
                       "conductor_types", "source", "revision"}, "ficha de borna")
        kind = _text(p, "kind")
        types = tuple(_text({"t": x}, "t") for x in _list(p, "conductor_types", 10))
        if kind not in KINDS or not types or len(types) != len(set(types)) or any(t not in CONDUCTOR_TYPES or t == "desconocido" for t in types):
            raise _fail("ficha: tipo de borna o de conductor inválido")
        low, high = _num(p, "section_min_mm2"), _num(p, "section_max_mm2")
        if low > high:
            raise _fail("ficha: intervalo de sección invertido")
        key = (_text(p, "manufacturer").casefold(), _text(p, "reference").casefold())
        if key in known:
            raise _fail("ficha duplicada")
        known.add(key)
        products.append({**p, "section_min_mm2": low, "section_max_mm2": high,
                         "max_current_a": _num(p, "max_current_a"),
                         "max_voltage_v": _num(p, "max_voltage_v"),
                         "conductor_types": types, "source": _text(p, "source"),
                         "revision": _text(p, "revision")})
    if not products:
        raise _fail("fichas de bornas ausentes")
    assigned, positions, assignments = set(), set(), []
    for row in _list(d, "assignments"):
        a = _obj(row, {"connection_id", "strip_id", "terminal_id", "manufacturer", "reference"}, "asignación")
        cid, strip, terminal = (_text(a, k) for k in ("connection_id", "strip_id", "terminal_id"))
        if cid in assigned or (strip, terminal) in positions:
            raise _fail("conexión o posición de borna duplicada")
        assigned.add(cid)
        positions.add((strip, terminal))
        assignments.append({k: _text(a, k) for k in ("connection_id", "strip_id", "terminal_id", "manufacturer", "reference")})
    accessories, keys = [], set()
    for row in _list(d, "accessories"):
        a = _obj(row, {"strip_id", "kind", "manufacturer", "reference", "required_quantity",
                       "installed_quantity", "source", "revision"}, "accesorio")
        strip, kind, manufacturer, ref = (_text(a, k) for k in ("strip_id", "kind", "manufacturer", "reference"))
        if kind not in ACCESSORIES or (strip, kind, manufacturer.casefold(), ref.casefold()) in keys:
            raise _fail("tipo de accesorio inválido o repetido")
        keys.add((strip, kind, manufacturer.casefold(), ref.casefold()))
        accessories.append({**a, "required_quantity": _count(a, "required_quantity"),
                            "installed_quantity": _count(a, "installed_quantity"),
                            "source": _text(a, "source"), "revision": _text(a, "revision")})
    return TerminalAssembly(strips, conns, tuple(assignments), tuple(products),
                            tuple(accessories), _text(d, "source"), _text(d, "revision"))


def check_terminal_assembly(spec: ElectricalSpec, plan: TerminalAssembly) -> dict:
    """Rechaza incompatibilidades verificables; nunca devuelve cumplimiento industrial."""
    issues: list[str] = []
    missing: list[str] = []
    connections = {c.connection_id: c for c in spec.connections}
    products = {(p["manufacturer"].casefold(), p["reference"].casefold()): p for p in plan.products}
    required = set(plan.terminal_connections)
    assigned = {a["connection_id"] for a in plan.assignments}
    missing.extend(f"{cid}: falta asignación a borna" for cid in sorted(required - assigned))
    issues.extend(f"{cid}: no requerido en bornero" for cid in sorted(assigned - required))
    counts: dict[str, int] = {}
    pe = 0
    for a in plan.assignments:
        cid, strip, ref = a["connection_id"], a["strip_id"], a["reference"]
        c = connections.get(cid)
        if c is None:
            issues.append(f"{cid}: conexión inexistente")
            continue
        if strip not in plan.strips:
            issues.append(f"{cid}: regleta no declarada: {strip}")
        if strip not in (c.from_tag, c.to_tag):
            issues.append(f"{cid}: no termina en regleta {strip}")
        product = products.get((a["manufacturer"].casefold(), ref.casefold()))
        if product is None:
            missing.append(f"{cid}: ficha de borna ausente ({ref})")
            continue
        counts[ref] = counts.get(ref, 0) + 1
        if not c.source.strip():
            missing.append(f"{cid}: fuente de conexión eléctrica ausente")
        is_pe = (c.function or "").upper() == "PE"
        pe += int(is_pe)
        if is_pe != (product["kind"] == "pe"):
            issues.append(f"{cid}: incompatibilidad PE")
        for k in ("section_mm2", "conductor_type", "voltage_v", "current_a"):
            if getattr(c, k) is None:
                missing.append(f"{cid}: falta {k}")
        if c.section_mm2 is not None and not product["section_min_mm2"] <= c.section_mm2 <= product["section_max_mm2"]:
            issues.append(f"{cid}: sección incompatible con {ref}")
        if c.conductor_type is not None and c.conductor_type not in product["conductor_types"]:
            issues.append(f"{cid}: tipo de conductor incompatible con {ref}")
        if c.voltage_v is not None and abs(c.voltage_v) > product["max_voltage_v"]:
            issues.append(f"{cid}: tensión superior a capacidad de {ref}")
        if c.current_a is not None and abs(c.current_a) > product["max_current_a"]:
            issues.append(f"{cid}: corriente superior a capacidad de {ref}")
    for cid in sorted(required - set(connections)):
        issues.append(f"{cid}: conexión requerida no existe")
    for strip in plan.strips:
        rows = [x for x in plan.accessories if x["strip_id"] == strip]
        if not rows:
            missing.append(f"{strip}: plan de accesorios no declarado")
        elif not any(x["kind"] == "tope" for x in rows):
            missing.append(f"{strip}: criterio de topes no declarado")
    for a in plan.accessories:
        if a["strip_id"] not in plan.strips:
            issues.append(f"accesorio para regleta inexistente: {a['strip_id']}")
        if a["installed_quantity"] < a["required_quantity"]:
            issues.append(f"{a['strip_id']}: faltan {a['kind']} {a['reference']}")
    return {
        "issues": issues, "missing": missing, "bornas": counts, "pe": pe,
        "regletas": list(plan.strips), "accesorios": len(plan.accessories),
        "source": plan.source, "revision": plan.revision,
        "unchecked": ["espacio y montaje físico", "compatibilidad accesorios-borna",
                      "BOM y cantidades recontadas en CAD", "puentes y continuidad",
                      "revisión de fichas por técnico"],
    }


def electrical_for_terminal_rules(raw: object) -> ElectricalSpec:
    """Valida la forma JSON cerrada antes del parser E-01 heredado.

    Se limita a datos aportados para BOR-01; no modifica el contrato E-01 ni
    sustituye sus verificaciones de secciones/corrientes/tensiones.
    """
    data = _obj(raw, {"connections", "cable_entries", "ambient"}, "especificación eléctrica")
    connections = _list(data, "connections")
    allowed_connection = {
        "connection_id", "from_tag", "to_tag", "function", "section_mm2",
        "conductor_type", "outer_diameter_mm", "voltage_v", "current_a", "circuit", "source",
    }
    for value in connections:
        item = _obj(value, allowed_connection, "conexión")
        for key in ("connection_id", "from_tag", "to_tag"):
            _text(item, key)
        if "source" in item and not isinstance(item["source"], str):
            raise _fail("source: debe ser texto")
    for value in _list(data if "cable_entries" in data else {"cable_entries": []},
                       "cable_entries", 100):
        item = _obj(value, {"entry_id", "cable_count", "outer_diameter_mm", "source"}, "entrada")
        _text(item, "entry_id")
    if "ambient" in data:
        _obj(data["ambient"], {"temperature_c", "altitude_m", "ip_required", "source"}, "ambiente")
    return spec_from_dict(data)
