# Agent workflow v0.2 — Implementation and acceptance plan

**Goal:** make the offline DXF core useful to an engineer working with a local AI coding agent, without requiring the engineer to write Python for each drawing.
**Architecture:** one validated plan and independent geometry engine; CLI and optional local MCP are adapters to the same workflow functions. Reusable synthetic templates and a guided review workflow are separate from transport.
**Stack:** Python 3.10+, ezdxf, JSON Schema, pytest; optional MCP SDK (stdio only).

## Scope and invariants
- Work against a DXF source copy; no native DWG writer/live editing, production data, source overwrite, automatic publication, fabrication or electrical approval.
- A schema-valid plan is a proposal, not proof that operations can safely apply: bind to current SHA-256, validate supported capabilities, independently inspect the output, and preserve the original.
- Only a fresh output and receipt; never use a real project as a test fixture.
- Local MCP workspace paths are relative and bounded; reject absolute/escape paths, symbolic links and unsafe collisions; no shell or network access in tools.

## Delivery sequence and acceptance

| Phase | Deliverable | Acceptance |
| --- | --- | --- |
| 1 | CLI and workflow API: inspect, validate, apply, verify | JSON stdout; explicit errors, source hash unchanged, typed operations validated, output readback, bad plan and collision tests |
| 2 | Parametric A4 and schematic symbol templates | Synthetic example and plan generated, checked geometrically; repeated use produces independent files; no construction claim |
| 3 | Local MCP adapter | Same API as CLI, stdio integration, path traversal/overwrite tests; optional dependency, tools list verified in real client transport |
| 4 | Agent guide, reusable request and example | Copy-and-paste commands, runnable workflow on clean inputs, receipt and source/output hash |
| 5 | Quality and distribution | Full tests, wheel installed separately, examples regenerated, Windows and Linux CI, exact staged-file privacy review, pull request. Never rewrite v0.1 history |

## Review focus
1. Wrong or changed source hash: reject before writing.
2. Malformed plan, duplicate keys, unsupported operations: explicit rejection.
3. Existing output, symlink, hard-link or source alias: no overwrite or escape.
4. An apparently successful DXF write with failed verification: no accepted candidate.
5. Native CAD and electrical checks: use distinct labels; no unverified claim or external publishing.
6. Fresh installed wheel: CLI, schema and MCP optional entry points usable without a source-tree import hack.
7. Every example and template synthetic, with no identifiable private material.

The public v0.1.0 remains unchanged until the v0.2 candidate has a green CI result. The private project is not a dependency.
