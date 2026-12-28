#!/usr/bin/env python3
"""MCP server for deep_research.py.

Two tools: `deep_research` runs the loop, `deep_research_health` runs the
offline selfcheck. The core is a plain CLI, so this server is a thin subprocess
wrapper — no daemon, no state, nothing to restart.

Environment:
  DR_CORE         path to deep_research.py (default: next to this file)
  DR_TIMEOUT      per-run timeout in seconds (default 900)
  DR_WSL_DISTRO   run the core inside this WSL distribution instead of locally
  DR_WSL_USER     WSL user (default: the distribution's default user)

The WSL mode exists because the core wants a Linux box with its browser and its
keys, while the MCP client may live on Windows. One server, two transports: the
same file runs the core locally, or shells into WSL when DR_WSL_DISTRO is set.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import time

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # mcp 2.x renamed FastMCP to MCPServer; same .tool/.run shape
    from mcp.server.mcpserver import MCPServer as FastMCP

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.environ.get("DR_CORE") or os.path.join(HERE, "deep_research.py")
TIMEOUT = int(os.environ.get("DR_TIMEOUT", "900"))
MAX_ROUNDS_CAP = 20
WSL_DISTRO = (os.environ.get("DR_WSL_DISTRO") or "").strip()
WSL_USER = (os.environ.get("DR_WSL_USER") or "").strip()
# sys.executable is a Windows path and means nothing inside the guest.
WSL_PYTHON = (os.environ.get("DR_WSL_PYTHON") or "python3").strip()

mcp = FastMCP("deep-research")


def _command(args: list[str]) -> list[str]:
    """The core invocation, local or through WSL.

    In WSL mode the core runs from its own directory, so its transcripts land
    next to it rather than in whatever directory the client happened to use.
    """
    if not WSL_DISTRO:
        return [sys.executable, CORE, *args]
    inner = "cd {} && {}".format(
        shlex.quote(os.path.dirname(CORE) or "."),
        " ".join(shlex.quote(x) for x in [WSL_PYTHON, CORE, *args]),
    )
    cmd = ["wsl.exe", "-d", WSL_DISTRO]
    if WSL_USER:
        cmd += ["-u", WSL_USER]
    # bash -c, not -lc: a login shell sources the profile, and anything it prints
    # to stdout would land in the answer.
    return cmd + ["--", "bash", "-c", inner]


def _child_env() -> dict:
    """UTF-8 for the child on every platform.

    Windows Python writes stdout in the console code page by default, so the
    core's Russian warnings would arrive as mojibake and the answer itself could
    be mangled. PYTHONIOENCODING pins the child; the parent decodes as UTF-8.
    """
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


@mcp.tool()
def deep_research(
    question: str,
    max_rounds: int = 12,
    model: str = "",
    hypotheses: bool = False,
    expand_queries: bool = False,
    wayback: bool = False,
) -> str:
    """Research a question on the web and return an answer with sources.

    Use this instead of running several web_search calls yourself when the
    answer needs three or more sources: a survey, a comparison, "what is known
    about X", or a fact that will go into a report. One call replaces the
    search-fetch-read loop, and every claim comes back with a numbered source.
    For a single known page it only burns time — fetch that page directly.

    A run takes 5-10 minutes at the default 12 rounds. Do not start it in
    parallel with other heavy work in the same session.

    The loop searches, fetches the pages it chose, and writes an answer where
    every claim carries a source. Model-chosen URLs pass an SSRF gate, and page
    text reaches the model inside a fence, so a hostile page cannot rewrite the
    task or fake the observation channel.

    Args:
        question: what to research, phrased as a question rather than keywords.
        max_rounds: search/fetch rounds; 12 by default, 20 at most.
        model: model id; empty means the first fallback model.
        hypotheses: audit load-bearing claims that no fetched page proves.
        expand_queries: extra reformulated search pass per round.
        wayback: archive.org snapshot when a fetch fails.
    """
    rounds = max(1, min(int(max_rounds or 12), MAX_ROUNDS_CAP))
    args = [question, "--max-rounds", str(rounds)]
    if model:
        args += ["--model", model]
    for flag, on in (
        ("--hypotheses", hypotheses),
        ("--expand-queries", expand_queries),
        ("--wayback", wayback),
    ):
        if on:
            args.append(flag)

    started = time.time()
    try:
        proc = subprocess.run(
            _command(args),
            cwd=None if WSL_DISTRO else HERE,
            capture_output=True,
            timeout=TIMEOUT,
            env=_child_env(),
        )
    except subprocess.TimeoutExpired:
        return (
            f"[deep-research] the run did not finish within {TIMEOUT}s. "
            "Lower max_rounds, or raise DR_TIMEOUT if the client allows it."
        )
    elapsed = int(time.time() - started)
    out = proc.stdout.decode("utf-8", "replace").strip()
    err = proc.stderr.decode("utf-8", "replace").strip()
    if proc.returncode != 0 or not out:
        tail = "\n".join((err or out).splitlines()[-12:])
        return f"[deep-research] run failed after {elapsed}s (rc={proc.returncode}).\n{tail}"
    return out


@mcp.tool()
def deep_research_health() -> str:
    """Check that the loop can run here, without touching the network.

    Runs the core selfcheck: the cascade order, the fence, the truncation
    markers, the SSRF gate and the provenance checks. A failure here means a
    run would misbehave, not merely be slow.
    """
    started = time.time()
    try:
        proc = subprocess.run(
            _command(["--selfcheck"]),
            cwd=None if WSL_DISTRO else HERE,
            capture_output=True,
            timeout=120,
            env=_child_env(),
        )
    except subprocess.TimeoutExpired:
        return "[deep-research health] selfcheck did not finish within 120s."
    elapsed = int(time.time() - started)
    out = proc.stdout.decode("utf-8", "replace").strip()
    err = proc.stderr.decode("utf-8", "replace").strip()
    where = f"WSL {WSL_DISTRO}" if WSL_DISTRO else "local"
    if proc.returncode == 0 and "selfcheck OK" in out:
        return f"[deep-research health] {elapsed}s · selfcheck OK · {where} · core: {CORE}"
    tail = "\n".join((err or out).splitlines()[-12:])
    return f"[deep-research health] {elapsed}s · selfcheck FAILED (rc={proc.returncode})\n{tail}"


@mcp.tool()
def check_url_ssrf(url: str) -> str:
    """Validate a URL against the SSRF gate without fetching it."""
    import json

    try:
        proc = subprocess.run(
            _command(["--check-url", url, "--json"]),
            cwd=None if WSL_DISTRO else HERE,
            capture_output=True,
            timeout=30,
            env=_child_env(),
        )
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "url": url, "reason": "timeout after 30s"})
    out = proc.stdout.decode("utf-8", "replace").strip()
    if out:
        return out
    err = proc.stderr.decode("utf-8", "replace").strip()
    return json.dumps({"ok": False, "url": url, "reason": err or f"rc={proc.returncode}"})


@mcp.tool()
def audit_provenance(markdown: str) -> str:
    """Audit inline [n] citations against a Sources / Источники section."""
    import json

    try:
        proc = subprocess.run(
            _command(["--audit-markdown", "-", "--json"]),
            cwd=None if WSL_DISTRO else HERE,
            input=markdown.encode("utf-8"),
            capture_output=True,
            timeout=30,
            env=_child_env(),
        )
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "issues": ["timeout after 30s"]})
    out = proc.stdout.decode("utf-8", "replace").strip()
    if out:
        return out
    err = proc.stderr.decode("utf-8", "replace").strip()
    return json.dumps({"ok": False, "issues": [err or f"rc={proc.returncode}"]})


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
