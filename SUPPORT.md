# Support and troubleshooting

Start with the [five-minute quickstart](README.md#quick-start-in-about-five-minutes). The public package is a local engineering prototype; there is no hosted service, and support is best effort.

| Symptom | Next step |
| --- | --- |
| Python or package not found | Run the explicit virtual-environment interpreter from the README; install from the repository root. |
| Dependency installation fails | Check Python 3.10+, network access for the initial install, and the pip error. The demos run locally once installed. |
| `DOCUMENT_CHANGED` or document mismatch | Reinspect the source, then generate a fresh plan with its actual SHA-256 and basename. Never edit the expected hash to force an old plan through. |
| `OUTPUT_EXISTS` | Choose fresh candidate and receipt filenames; do not overwrite or delete the original. |
| `INVALID_UNITS` | Inspect drawing units. The offline workflow requires a source in millimetres; do not silently assume units. |
| `CAPABILITY_UNSUPPORTED` or `EXTERNAL_REFERENCE` | Use a supported DXF workflow and review dependencies outside this tool. Native DWG and linked resources are not supported. |
| MCP tool missing or write rejected | Check the local workspace, host configuration and operator write opt-in. The [MCP smoke test](docs/mcp.md#quick-stdio-smoke-test) validates transport without an AI account. |
| `READBACK_FAILED` | Stop. Inspect the checks and review the actual drawing; do not publish or elevate the candidate to a released drawing. |

For help with an actual defect, open a [synthetic bug report](https://github.com/iagorobo24-hub/AutoCAD-Agentico-public/issues/new/choose). A feature proposal should explain the workflow, alternatives and verifiable acceptance criteria. Do not attach real client drawings, company libraries, secrets, or personal paths. Security reports must follow [SECURITY.md](SECURITY.md).
