# Contributing

1. Reproduce the issue using synthetic geometry and a separate output directory.
2. Install the project with its development dependencies and run the offline suite.
3. Add a regression test for behavior changes; describe the expected invariants and failure mode.
4. Keep source drawings immutable and validate the resulting drawing through independent readback.
5. Submit a focused pull request with test results, assumptions and limitations.

Do not submit real customer drawings, proprietary libraries, credentials, personal information or production material. Never claim geometric tests certify electrical installation safety. Native AutoCAD behavior and construction acceptance require separate review.

## First contribution

Use the [README quickstart](README.md#quick-start-in-about-five-minutes) and then install `.[dev,mcp,visuals]` into the same virtual environment to exercise all optional tests. Run `python -m pytest -q` with that environment's interpreter; the optional MCP integration test connects real local stdio processes. Use a topic branch and the pull request checklist. A synthetic minimal reproduction and exact test output help us review your change.

For support, see [SUPPORT.md](SUPPORT.md). For security issues, use [SECURITY.md](SECURITY.md); community expectations are in [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
