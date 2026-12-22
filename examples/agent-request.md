# Reusable request for a local coding agent

Goal: make **[specific CAD edit]** to a copy of **[input.dxf]**.

Allowed changes: [list layers, components, dimensions or annotations]. Preserve: [original geometry, cross-references, units, other components]. Unknowns: [list anything not proven; do not guess].

Use AutoCAD Agentico's CLI or local MCP to inspect, author a typed JSON plan, validate, apply to a new output and independently verify. Keep the source SHA-256 unchanged. Do not overwrite any file or use a live CAD session, do not create or alter electrical connections outside the confirmed scope. If unsupported or uncertain, record the problem instead of bypassing controls.

Return the original hash, plan, candidate DXF, validation receipt and independent verification result, plus a short change list and unanswered questions. Mark this candidate as for human review, never as construction-approved.
