# Changelog

## v0.2.0 — 2026-12-28
- Added standalone `--check-url <url> [--json]` SSRF gate CLI and `check_url_ssrf` MCP tool.
- Added standalone `--audit-markdown <path|-> [--json]` citation provenance auditor CLI and `audit_provenance` MCP tool.
- Added `--version` flag (`deep-research-lane 0.2.0`).
- Added `pyproject.toml` packaging with console scripts (`deep-research-lane`, `deep-research-mcp`, `deep-research-probe`) and zero core runtime dependencies.
- Added stdlib `unittest` suite (`tests/test_v020_tools.py`), mirrored in `scripts/ci_local.py`, and GitHub Actions CI matrix (Python 3.10 / 3.11 / 3.12).

## v0.1.0
- Initial public release: agentic `SEARCH`/`FETCH`/`DONE` loop, SSRF gate, per-run nonce injection fence, truncation markers, provenance checks, and MCP server wrapper.
