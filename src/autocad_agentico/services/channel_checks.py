"""CAN-01: rutas, radios, segregación, accesibilidad y accesorios declarados.

No obtiene geometría del DWG. Incluso si todos los datos aportados coinciden, el
resultado sigue siendo parcial hasta medición física y verificación documental.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from autocad_agentico.contracts.errors import CadError, CadErrorCode

ACCESSORY_KINDS = frozenset({"tapa", "union", "separador", "fijacion", "esquina", "terminal"})


def _fail(text):
    return CadError(CadErrorCode.VALIDATION_FAILED, text)


def _obj(data, allowed, label):
    if not isinstance(data, dict) or set(data) - allowed:
        raise _fail(f"{label}: objeto inválido o campos desconocidos")
    return data


def _text(data, field):
    val = data.get(field)
    if not isinstance(val, str) or not val.strip():
        raise _fail(f"{field}: texto obligatorio")
    return val.strip()


def _number(data, field, *, zero=False):
    val = data.get(field)
    if (isinstance(val, bool) or not isinstance(val, (int, float)) or
            not math.isfinite(val) or val < 0 or (val == 0 and not zero)):
        raise _fail(f"{field}: se necesita medida finita no {'negativa' if zero else 'nula'}")
    return float(val)


def _count(data, field):
    val = data.get(field)
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise _fail(f"{field}: cantidad entera no negativa")
    return val


def _channel(data, field):
    val = data.get(field)
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise _fail(f"{field}: ID de tramo debe ser entero positivo")
    return val


def _list(data, field, limit=250):
    val = data.get(field)
    if not isinstance(val, list) or len(val) > limit:
        raise _fail(f"{field}: lista de máximo {limit} elementos")
    return val


@dataclass(frozen=True)
class ChannelRoutePlan:
    routes: tuple[dict, ...]
    routed_connection_ids: tuple[str, ...]
    separations: tuple[dict, ...]
    accesses: tuple[dict, ...]
    accessories: tuple[dict, ...]
    source: str
    revision: str


def route_plan_from_dict(value: object) -> ChannelRoutePlan:
    data = _obj(value, {"routes", "routed_connection_ids", "separations", "accesses", "accessories", "source", "revision"}, "ruteo")
    required = tuple(_text({"id": x}, "id") for x in _list(data, "routed_connection_ids"))
    if not required or len(required) != len(set(required)):
        raise _fail("lista explícita de conexiones a rutear ausente o repetida")
    routes, seen = [], set()
    for raw in _list(data, "routes"):
        r = _obj(raw, {"connection_id", "channel_ids", "circuit_class", "required_radius_mm",
                       "observed_radius_mm", "source", "revision"}, "ruta")
        conn = _text(r, "connection_id")
        if conn in seen:
            raise _fail(f"conexión repetida en rutas: {conn}")
        seen.add(conn)
        ids = tuple(_channel({"id": x}, "id") for x in _list(r, "channel_ids", 100))
        if not ids or len(ids) != len(set(ids)):
            raise _fail(f"ruta {conn}: se necesitan tramos únicos")
        routes.append({**r, "channel_ids": ids, "circuit_class": _text(r, "circuit_class"),
                       "required_radius_mm": _number(r, "required_radius_mm"),
                       "observed_radius_mm": _number(r, "observed_radius_mm", zero=True),
                       "source": _text(r, "source"), "revision": _text(r, "revision")})
    if not routes:
        raise _fail("rutas de cable no declaradas")
    separation, seen = [], set()
    for raw in _list(data, "separations"):
        r = _obj(raw, {"channel_id", "class_a", "class_b", "required_mm",
                       "observed_mm", "source", "revision"}, "separación")
        cid = _channel(r, "channel_id")
        a, b = _text(r, "class_a"), _text(r, "class_b")
        if a == b:
            raise _fail("segregación requiere dos clases diferentes")
        key = (cid, *sorted((a, b)))
        if key in seen:
            raise _fail("separación de circuitos duplicada")
        seen.add(key)
        separation.append({**r, "channel_id": cid, "class_a": a, "class_b": b,
                           "required_mm": _number(r, "required_mm", zero=True),
                           "observed_mm": _number(r, "observed_mm", zero=True),
                           "source": _text(r, "source"), "revision": _text(r, "revision")})
    accesses, seen = [], set()
    for raw in _list(data, "accesses"):
        a = _obj(raw, {"channel_id", "required_mm", "observed_mm", "source", "revision"}, "acceso")
        cid = _channel(a, "channel_id")
        if cid in seen:
            raise _fail("acceso duplicado por tramo")
        seen.add(cid)
        accesses.append({**a, "channel_id": cid, "required_mm": _number(a, "required_mm", zero=True),
                         "observed_mm": _number(a, "observed_mm", zero=True),
                         "source": _text(a, "source"), "revision": _text(a, "revision")})
    accessories, seen = [], set()
    for raw in _list(data, "accessories"):
        a = _obj(raw, {"channel_id", "kind", "reference", "manufacturer", "required_quantity",
                       "installed_quantity", "source", "revision"}, "accesorio")
        cid = _channel(a, "channel_id")
        kind, ref, mfr = _text(a, "kind"), _text(a, "reference"), _text(a, "manufacturer")
        if kind not in ACCESSORY_KINDS or (cid, kind, ref, mfr) in seen:
            raise _fail("accesorio de canaleta inválido o duplicado")
        seen.add((cid, kind, ref, mfr))
        accessories.append({**a, "channel_id": cid, "kind": kind,
                            "required_quantity": _count(a, "required_quantity"),
                            "installed_quantity": _count(a, "installed_quantity"),
                            "source": _text(a, "source"), "revision": _text(a, "revision")})
    return ChannelRoutePlan(tuple(routes), required, tuple(separation), tuple(accesses),
                            tuple(accessories), _text(data, "source"), _text(data, "revision"))


def check_route_plan(order, plan: ChannelRoutePlan) -> dict:
    """Contrasta lo declarado con el encargo; jamás infiere rutas del plano."""
    issues, missing = [], []
    channels = {c.tramo for c in order.channels}
    known_connections = {c.connection_id for c in order.connections}
    expected = set(plan.routed_connection_ids)
    actual = {r["connection_id"] for r in plan.routes}
    issues.extend(f"conexión solicitada no existe: {cid}" for cid in sorted(expected - known_connections))
    issues.extend(f"ruta no prevista para conexión {cid}" for cid in sorted(actual - expected))
    missing.extend(f"conexión {cid}: ruta no declarada" for cid in sorted(expected - actual))
    classes: dict[int, set[str]] = {cid: set() for cid in channels}
    routed: set[int] = set()
    for r in plan.routes:
        if r["connection_id"] not in known_connections:
            issues.append(f"ruta para conexión inexistente: {r['connection_id']}")
        for cid in r["channel_ids"]:
            if cid not in channels:
                issues.append(f"ruta {r['connection_id']} usa tramo inexistente {cid}")
                continue
            classes[cid].add(r["circuit_class"])
            routed.add(cid)
        if r["observed_radius_mm"] < r["required_radius_mm"]:
            issues.append(f"ruta {r['connection_id']}: radio de curvatura insuficiente")
    for cid in sorted(channels - routed):
        missing.append(f"tramo {cid}: rutas sin revisar")
    observed_pairs = {(s["channel_id"], *sorted((s["class_a"], s["class_b"]))) for s in plan.separations}
    for cid, kinds in classes.items():
        for a, b in itertools.combinations(sorted(kinds), 2):
            if (cid, a, b) not in observed_pairs:
                missing.append(f"tramo {cid}: falta criterio de segregación {a}/{b}")
    for s in plan.separations:
        cid = s["channel_id"]
        if cid not in channels or not {s["class_a"], s["class_b"]}.issubset(classes.get(cid, set())):
            issues.append(f"tramo {cid}: segregación no corresponde a clases en ruta")
        if s["observed_mm"] < s["required_mm"]:
            issues.append(f"tramo {cid}: separación de circuitos insuficiente")
    access = {a["channel_id"]: a for a in plan.accesses}
    for cid in sorted(channels - set(access)):
        missing.append(f"tramo {cid}: accesibilidad sin revisar")
    for a in plan.accesses:
        if a["channel_id"] not in channels:
            issues.append(f"acceso de tramo inexistente: {a['channel_id']}")
        if a["observed_mm"] < a["required_mm"]:
            issues.append(f"tramo {a['channel_id']}: acceso insuficiente")
    by_channel: dict[int, list[dict]] = {cid: [] for cid in channels}
    for a in plan.accessories:
        cid = a["channel_id"]
        if cid not in channels:
            issues.append(f"accesorio de tramo inexistente {cid}")
        else:
            by_channel[cid].append(a)
        if a["installed_quantity"] < a["required_quantity"]:
            issues.append(f"tramo {cid}: falta accesorio {a['reference']}")
    for cid, rows in by_channel.items():
        if not rows:
            missing.append(f"tramo {cid}: accesorios sin revisar")
    return {
        "issues": issues, "missing": missing, "rutas": len(plan.routes),
        "tramos": len(channels), "segregaciones": len(plan.separations),
        "source": plan.source, "revision": plan.revision,
        "unchecked": ["geometría y rutas reales en DWG", "fuentes de radios y segregación",
                      "fijaciones y accesorios montados", "sección útil y tapa de canaleta"],
    }
