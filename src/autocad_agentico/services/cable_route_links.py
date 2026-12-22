"""CAB-01 ↔ CAN-01: interfaz declarada entre entrada y extremo de canaleta.

No se supone que todo conductor use canaleta o atraviese el armario.
El técnico delimita el ámbito explícitamente mediante route_link_scope.
Una coincidencia declarada nunca acredita posición real en el DWG.
"""
from __future__ import annotations

from typing import Any


def check_cable_route_links(order: Any, cable_plan: Any, route_plan: Any | None) -> dict[str, Any]:
    """Compara conexiones, entrada y primer/último tramo de rutas declaradas."""
    issues: list[str] = []
    missing: list[str] = []
    entries = {e.entry_id: e for e in cable_plan.entries}
    known_connections = {c.connection_id for c in order.connections}
    channel_ids = {c.tramo for c in order.channels}
    assigned = {
        cid: entry.entry_id
        for entry in cable_plan.entries
        for cid in entry.connection_ids
    }
    scope = set(cable_plan.route_link_scope)
    links = {link["connection_id"]: link for link in cable_plan.route_links}
    for connection_id in sorted(scope):
        if connection_id not in known_connections:
            issues.append(f"conexión {connection_id}: vínculo fuera del encargo")
        if connection_id not in assigned:
            issues.append(f"conexión {connection_id}: sin entrada de cable asignada")
        if connection_id not in links:
            missing.append(f"conexión {connection_id}: falta vínculo al extremo de canaleta")
    for cid, link in links.items():
        entry = entries.get(link["entry_id"])
        if entry is None or cid not in entry.connection_ids or assigned.get(cid) != link["entry_id"]:
            issues.append(f"conexión {cid}: vínculo a entrada incorrecta {link['entry_id']}")
        if link["channel_id"] not in channel_ids:
            issues.append(f"conexión {cid}: tramo de interfaz inexistente {link['channel_id']}")
    if route_plan is None:
        missing.append("no se ha aportado channel_route_plan para cotejar los vínculos")
    else:
        routed_ids = set(route_plan.routed_connection_ids)
        routes = {r["connection_id"]: r for r in route_plan.routes}
        for cid in sorted(scope):
            if cid not in routed_ids:
                issues.append(f"conexión {cid}: fuera del ámbito de canaletas declarado")
            route = routes.get(cid)
            if route is None:
                missing.append(f"conexión {cid}: ruta de canaleta no declarada")
                continue
            link = links.get(cid)
            if link is None:
                continue
            expected = route["channel_ids"][0 if link["end"] == "first" else -1]
            if expected != link["channel_id"]:
                issues.append(
                    f"conexión {cid}: extremo {link['end']} de ruta es tramo "
                    f"{expected}, no tramo {link['channel_id']}"
                )
    return {
        "issues": issues, "missing": missing,
        "route_link_scope": sorted(scope),
        "linked_connections": sorted(links),
        "links": [
            {key: link[key] for key in ("entry_id", "connection_id", "channel_id", "end", "source", "revision")}
            for link in cable_plan.route_links
        ],
        "unchecked": [
            "posición física entre prensaestopas y canaleta",
            "continuidad real de conductor y radios de entrada",
            "IP, accesibilidad y montaje de la interfaz",
        ],
    }


__all__ = ["check_cable_route_links"]
