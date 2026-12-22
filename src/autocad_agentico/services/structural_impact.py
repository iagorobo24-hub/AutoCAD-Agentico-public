"""Análisis de impacto eléctrico leído del contrato; nunca modifica bornas ni hilos."""
from __future__ import annotations

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.order import OrderSpec


def assess_structural_impact(order: OrderSpec, tags: tuple[str, ...]) -> dict:
    """Informe determinista sobre relaciones declaradas y bloqueo conservador.

    No infiere ausencia de cableado cuando no existen filas de conexión.
    """
    known = {tag for component in order.components for tag in component.tags}
    if not tags or len(tags) != len(set(tags)) or any(tag not in known for tag in tags):
        raise CadError(CadErrorCode.VALIDATION_FAILED,
                       "impacto estructural: TAG inexistente, duplicado o lista vacía")
    terminal_by_id = {t.terminal_id: t for t in order.terminals}
    inspected = []
    for tag in tags:
        terminals = sorted((t for t in order.terminals if t.component_tag == tag),
                           key=lambda t: t.terminal_id)
        ids = {t.terminal_id for t in terminals}
        links = sorted((c for c in order.connections
                        if c.from_terminal in ids or c.to_terminal in ids),
                       key=lambda c: c.connection_id)
        neighbors = sorted({
            terminal_by_id[endpoint].component_tag
            for con in links for endpoint in (con.from_terminal, con.to_terminal)
            if endpoint in terminal_by_id and terminal_by_id[endpoint].component_tag != tag
        })
        memberships = sorted(g.group_id for g in order.groups if tag in g.tags)
        inspected.append({
            "tag": tag,
            "terminals": [{"terminal_id": t.terminal_id, "designation": t.designation}
                          for t in terminals],
            "connections": [{"connection_id": c.connection_id, "from_terminal": c.from_terminal,
                             "to_terminal": c.to_terminal, "potential": c.potential,
                             "conductor_mm2": c.conductor_mm2} for c in links],
            "connected_component_tags": neighbors,
            "groups": memberships,
        })
    global_blockers = []
    if order.terminals:
        global_blockers.append("BORNES_DECLARADOS")
    if order.connections:
        global_blockers.append("CONEXIONES_DECLARADAS")
    if order.groups:
        global_blockers.append("GRUPOS_FUNCIONALES")
    return {
        "project_id": order.project_id,
        "revision": order.revision,
        "requested_tags": list(tags),
        "affected": inspected,
        "declared_terminals_total": len(order.terminals),
        "declared_connections_total": len(order.connections),
        "global_blockers": global_blockers,
        "structural_edit_contract": (
            "BLOQUEADO" if global_blockers else "SOLO_CON_ENCARGO_COMPLETO_CONFIRMADO"
        ),
        "automatic_electrical_edits_permitted": False,
        "requires_human_electrical_review": True,
        "notice": "La ausencia de relaciones declaradas NO demuestra ausencia física de cableado.",
    }
