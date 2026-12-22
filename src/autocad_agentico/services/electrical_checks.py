"""ELE-01: comprobaciones parciales de tensión, función y conductor.

Se evalúan valores declarados y trazables. No se calcula coordinación,
selectividad, cortocircuito, poder de corte ni protección contra contactos.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from autocad_agentico.contracts.errors import CadError, CadErrorCode

KINDS = frozenset({"ac", "dc"})
ROLES = frozenset({"load", "coil", "protection"})


def _invalid(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def _obj(value: object, allowed: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) - allowed:
        raise _invalid(f"{label}: objeto inválido o campos desconocidos")
    return value


def _str(value: dict, field: str) -> str:
    data = value.get(field)
    if not isinstance(data, str) or not data.strip():
        raise _invalid(f"{field}: texto obligatorio")
    return data.strip()


def _num(value: dict, field: str, *, zero: bool = False) -> float:
    data = value.get(field)
    if (isinstance(data, bool) or not isinstance(data, (int, float))
            or not math.isfinite(data) or data < 0 or (data == 0 and not zero)):
        raise _invalid(f"{field}: número finito positivo obligatorio")
    return float(data)


def _array(value: dict, field: str, limit: int = 200) -> list:
    result = value.get(field)
    if not isinstance(result, list) or len(result) > limit:
        raise _invalid(f"{field}: lista obligatoria de máximo {limit} elementos")
    return result


def _kind(value: dict, field: str) -> str:
    result = _str(value, field).lower()
    if result not in KINDS:
        raise _invalid(f"{field}: usar ac o dc")
    return result


@dataclass(frozen=True)
class ElectricalSelectionPlan:
    supplies: tuple[dict, ...]
    required_device_tags: tuple[str, ...]
    devices: tuple[dict, ...]
    required_connection_ids: tuple[str, ...]
    conductors: tuple[dict, ...]
    source: str
    revision: str


def selection_from_dict(raw: object) -> ElectricalSelectionPlan:
    data = _obj(raw, {"supplies", "required_device_tags", "devices",
                      "required_connection_ids", "conductors", "source", "revision"}, "selección eléctrica")
    supplies, ids = [], set()
    for raw_supply in _array(data, "supplies", 50):
        supply = _obj(raw_supply, {"id", "voltage_v", "kind", "source", "revision"}, "red")
        sid = _str(supply, "id")
        if sid in ids:
            raise _invalid(f"red duplicada: {sid}")
        ids.add(sid)
        supplies.append({"id": sid, "voltage_v": _num(supply, "voltage_v"),
                         "kind": _kind(supply, "kind"), "source": _str(supply, "source"),
                         "revision": _str(supply, "revision")})
    if not supplies:
        raise _invalid("al menos una red declarada es necesaria")
    required_tags = tuple(_str({"id": x}, "id") for x in _array(data, "required_device_tags"))
    required_connections = tuple(_str({"id": x}, "id") for x in _array(data, "required_connection_ids"))
    if len(set(required_tags)) != len(required_tags) or len(set(required_connections)) != len(required_connections):
        raise _invalid("ámbito de comprobación con identificadores duplicados")
    devices, seen = [], set()
    for raw_device in _array(data, "devices"):
        dev = _obj(raw_device, {"tag", "role", "supply_id", "kind", "voltage_min_v",
                               "voltage_max_v", "design_current_a", "rated_current_a",
                               "source", "revision"}, "equipo")
        tag, role = _str(dev, "tag"), _str(dev, "role")
        if role not in ROLES or tag in seen:
            raise _invalid(f"TAG o función duplicados/incorrectos: {tag}")
        seen.add(tag)
        lower = _num(dev, "voltage_min_v", zero=True)
        upper = _num(dev, "voltage_max_v")
        if lower > upper:
            raise _invalid(f"{tag}: rango de tensión invertido")
        design = _num(dev, "design_current_a", zero=True) if "design_current_a" in dev else None
        rated = _num(dev, "rated_current_a") if "rated_current_a" in dev else None
        devices.append({"tag": tag, "role": role, "supply_id": _str(dev, "supply_id"),
                        "kind": _kind(dev, "kind"), "voltage_min_v": lower, "voltage_max_v": upper,
                        "design_current_a": design, "rated_current_a": rated,
                        "source": _str(dev, "source"), "revision": _str(dev, "revision")})
    conductors, seen = [], set()
    for raw_conductor in _array(data, "conductors"):
        conductor = _obj(raw_conductor, {"connection_id", "supply_id", "design_current_a",
                                       "derated_ampacity_a", "source", "revision"}, "conductor")
        cid = _str(conductor, "connection_id")
        if cid in seen:
            raise _invalid(f"conductor duplicado: {cid}")
        seen.add(cid)
        conductors.append({"connection_id": cid, "supply_id": _str(conductor, "supply_id"),
                           "design_current_a": _num(conductor, "design_current_a", zero=True),
                           "derated_ampacity_a": _num(conductor, "derated_ampacity_a"),
                           "source": _str(conductor, "source"), "revision": _str(conductor, "revision")})
    return ElectricalSelectionPlan(tuple(supplies), required_tags, tuple(devices),
                                   required_connections, tuple(conductors),
                                   _str(data, "source"), _str(data, "revision"))


def check_electrical_selection(order, plan: ElectricalSelectionPlan) -> dict:
    """Solo inconsistencias ciertas y cobertura declarada; nunca homologación."""
    issues: list[str] = []
    missing: list[str] = []
    supplies = {s["id"]: s for s in plan.supplies}
    tags = {tag for component in order.components for tag in component.tags}
    connections = {c.connection_id for c in order.connections}
    required_tags = set(plan.required_device_tags)
    required_connections = set(plan.required_connection_ids)
    actual_tags = {d["tag"] for d in plan.devices}
    actual_connections = {c["connection_id"] for c in plan.conductors}

    for tag in sorted(required_tags - tags):
        issues.append(f"TAG exigido inexistente: {tag}")
    for tag in sorted(actual_tags - tags):
        issues.append(f"equipo inexistente: {tag}")
    for tag in sorted(actual_tags - required_tags):
        issues.append(f"equipo fuera de ámbito: {tag}")
    missing.extend(f"falta ficha eléctrica de TAG {tag}" for tag in sorted(required_tags - actual_tags))
    for cid in sorted(required_connections - connections):
        issues.append(f"conexión exigida inexistente: {cid}")
    for cid in sorted(actual_connections - connections):
        issues.append(f"conductor de conexión inexistente: {cid}")
    for cid in sorted(actual_connections - required_connections):
        issues.append(f"conductor fuera de ámbito: {cid}")
    missing.extend(f"falta capacidad de conductor {cid}" for cid in sorted(required_connections - actual_connections))

    for dev in plan.devices:
        sid, tag = dev["supply_id"], dev["tag"]
        supply = supplies.get(sid)
        if supply is None:
            issues.append(f"{tag}: red inexistente {sid}")
            continue
        if dev["kind"] != supply["kind"]:
            issues.append(f"{tag}: tipo AC/DC incompatible con {sid}")
        if not dev["voltage_min_v"] <= supply["voltage_v"] <= dev["voltage_max_v"]:
            issues.append(f"{tag}: tensión de servicio incompatible con ficha declarada")
        if dev["role"] == "load":
            if dev["design_current_a"] is None or dev["rated_current_a"] is None:
                missing.append(f"{tag}: corriente de diseño o máxima admisible ausente")
            elif dev["design_current_a"] > dev["rated_current_a"]:
                issues.append(f"{tag}: corriente de diseño superior a capacidad declarada")
        if dev["role"] == "protection" and dev["rated_current_a"] is None:
            missing.append(f"{tag}: corriente nominal de protección ausente")

    for conductor in plan.conductors:
        cid, sid = conductor["connection_id"], conductor["supply_id"]
        if sid not in supplies:
            issues.append(f"{cid}: red de conductor inexistente {sid}")
        if conductor["design_current_a"] > conductor["derated_ampacity_a"]:
            issues.append(f"{cid}: corriente de diseño superior a ampacidad corregida declarada")
    if not required_tags and not required_connections:
        missing.append("ámbito de equipos y conexiones a comprobar no declarado")
    return {
        "issues": issues, "missing": missing,
        "devices_checked": len(plan.devices), "conductors_checked": len(plan.conductors),
        "source": plan.source, "revision": plan.revision,
        "unchecked": ["coordinación y selectividad de protecciones", "cortocircuito y poder de corte",
                      "filiación y curvas tiempo-corriente", "derating y cálculo independiente",
                      "verificación de fichas y conexiones físicas", "revisión profesional"],
    }
