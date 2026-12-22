# Security

This project is an engineering prototype, not a safety-certified design tool. Treat untrusted CAD inputs as data; isolate work on copies and verify output before use. Do not include production drawings, logs, credentials or sensitive details in public issues.

## Private reporting

Use [GitHub private vulnerability reporting](https://github.com/iagorobo24-hub/AutoCAD-Agentico-public/security/advisories/new) for suspected vulnerabilities. Do not post exploit details, customer data or credentials in a public issue. If the private reporting form is unavailable, open a minimal issue asking for a private reporting channel, without including any sensitive details.

Include the affected version, a minimal synthetic reproduction, impact and affected workflow. For local MCP usage, use a dedicated workspace and a least-privilege account. The application path checks are not an OS sandbox; do not process hostile CAD input or expose real client drawings to an AI provider. The default local MCP connection is read-only. See [MCP boundaries](docs/mcp.md#boundary-and-limitations).

Supported version: current 0.2.x public development line. Security fixes are best effort; independent engineering approval is required for real installations.
