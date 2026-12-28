"""Unit and CLI tests for deep-research-lane v0.2.0 standalone tools."""
from __future__ import annotations

import importlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "deep_research.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import deep_research as dr  # noqa: E402


def _run_core(args: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, str(CORE), *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
        check=False,
    )


class V020ToolsTest(unittest.TestCase):
    def test_cli_version(self) -> None:
        proc = _run_core(["--version"])
        self.assertEqual(proc.returncode, 0)
        self.assertIn("0.2.0", proc.stdout)

    def test_check_url_ssrf_blocks_hostile_urls(self) -> None:
        hostile = [
            "file:///etc/passwd",
            "gopher://127.0.0.1:70/",
            "http://127.0.0.1:8080/",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/",
            "http://localhost:8766/",
        ]
        for url in hostile:
            res = dr.check_url_ssrf(url)
            self.assertFalse(res["ok"], f"expected block for {url}")
            proc = _run_core(["--check-url", url, "--json"])
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            self.assertFalse(payload["ok"])

    def test_check_url_ssrf_allows_public_ip_mocked(self) -> None:
        fake_info = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
        with mock.patch.object(dr, "_real_getaddrinfo", return_value=fake_info):
            res = dr.check_url_ssrf("https://example.com/")
        self.assertTrue(res["ok"])
        self.assertEqual(res["url"], "https://example.com/")

    def test_audit_provenance_clean_and_comma_groups_and_markdown_links(self) -> None:
        md = (
            "# Report\n\n"
            "Claim one [1]. Claim pair [1, 2]. Link [99](https://example.com/doc).\n\n"
            "## Sources\n"
            "- [1] https://example.com/a — primary\n"
            "- [2] https://example.com/b — secondary\n\n"
            "## Unverified\n"
            "- Open question\n"
        )
        res = dr.audit_markdown_provenance(md)
        self.assertTrue(res["ok"])
        self.assertTrue(res["has_sources_section"])
        self.assertTrue(res["has_unverified_section"])
        self.assertEqual(res["cited_numbers"], [1, 2])
        self.assertEqual(res["listed_numbers"], [1, 2])
        self.assertEqual(res["dangling_citations"], [])
        self.assertEqual(res["source_holes"], [])

    def test_audit_provenance_catches_dangling_holes_and_missing_sources(self) -> None:
        dangling_md = (
            "Claim [1] and [3].\n\n"
            "## Источники\n"
            "- [1] https://example.com/a\n"
        )
        res = dr.audit_markdown_provenance(dangling_md)
        self.assertFalse(res["ok"])
        self.assertEqual(res["dangling_citations"], [3])

        hole_md = (
            "Claim [1] and [3].\n\n"
            "## Sources\n"
            "- [1] https://example.com/a\n"
            "- [3] https://example.com/c\n"
        )
        res_hole = dr.audit_markdown_provenance(hole_md)
        self.assertFalse(res_hole["ok"])
        self.assertEqual(res_hole["source_holes"], [2])

        no_src_md = "Claim with citation [1] but no list."
        res_missing = dr.audit_markdown_provenance(no_src_md)
        self.assertFalse(res_missing["ok"])
        self.assertFalse(res_missing["has_sources_section"])
        self.assertEqual(res_missing["dangling_citations"], [1])

    def test_cli_audit_markdown_file_and_stdin(self) -> None:
        clean = "Fact [1].\n\n## Sources\n- [1] https://example.com/1\n"
        broken = "Fact [2].\n\n## Sources\n- [1] https://example.com/1\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.md"
            path.write_text(clean, encoding="utf-8")
            p_file = _run_core(["--audit-markdown", str(path), "--json"])
            self.assertEqual(p_file.returncode, 0)
            self.assertTrue(json.loads(p_file.stdout)["ok"])
        p_stdin = _run_core(["--audit-markdown", "-", "--json"], stdin_text=broken)
        self.assertEqual(p_stdin.returncode, 1)
        self.assertFalse(json.loads(p_stdin.stdout)["ok"])

    def test_mcp_server_new_tools_with_stub(self) -> None:
        mcp_pkg = types.ModuleType("mcp")
        server_pkg = types.ModuleType("mcp.server")
        fastmcp_mod = types.ModuleType("mcp.server.fastmcp")

        class _FakeFastMCP:
            def __init__(self, name: str) -> None:
                self.name = name

            def tool(self):
                def _decorator(fn):
                    return fn
                return _decorator

            def run(self) -> None:
                return None

        fastmcp_mod.FastMCP = _FakeFastMCP
        with mock.patch.dict(
            sys.modules,
            {
                "mcp": mcp_pkg,
                "mcp.server": server_pkg,
                "mcp.server.fastmcp": fastmcp_mod,
            },
        ):
            sys.modules.pop("mcp_server", None)
            ms = importlib.import_module("mcp_server")
            blocked = json.loads(ms.check_url_ssrf("http://127.0.0.1/"))
            self.assertFalse(blocked["ok"])
            ok_audit = json.loads(
                ms.audit_provenance("Fact [1].\n\n## Sources\n- [1] https://example.com\n")
            )
            self.assertTrue(ok_audit["ok"])
            bad_audit = json.loads(
                ms.audit_provenance("Fact [2].\n\n## Sources\n- [1] https://example.com\n")
            )
            self.assertFalse(bad_audit["ok"])


if __name__ == "__main__":
    unittest.main()
