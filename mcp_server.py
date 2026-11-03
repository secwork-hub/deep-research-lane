#!/usr/bin/env python3
"""MCP server for deep_research.py.

Two tools: `deep_research` runs the loop, `deep_research_health` runs the
offline selfcheck. The core is a plain CLI, so this server is a thin subprocess
wrapper — no daemon, no state, nothing to restart.

Environment:
  DR_CORE     path to deep_research.py (default: next to this file)
  DR_TIMEOUT  per-run timeout in seconds (default 900)
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

from mcp.server.fastmcp import FastMCP

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.environ.get("DR_CORE") or os.path.join(HERE, "deep_research.py")
TIMEOUT = int(os.environ.get("DR_TIMEOUT", "900"))
MAX_ROUNDS_CAP = 20

mcp = FastMCP("deep-research")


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
    cmd = [sys.executable, CORE, question, "--max-rounds", str(rounds)]
    if model:
        cmd += ["--model", model]
    for flag, on in (
        ("--hypotheses", hypotheses),
        ("--expand-queries", expand_queries),
        ("--wayback", wayback),
    ):
        if on:
            cmd.append(flag)

    started = time.time()
    try:
        proc = subprocess.run(
            cmd, cwd=HERE, capture_output=True, timeout=TIMEOUT, env=_child_env()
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
            [sys.executable, CORE, "--selfcheck"],
            cwd=HERE,
            capture_output=True,
            timeout=120,
            env=_child_env(),
        )
    except subprocess.TimeoutExpired:
        return "[deep-research health] selfcheck did not finish within 120s."
    elapsed = int(time.time() - started)
    out = proc.stdout.decode("utf-8", "replace").strip()
    err = proc.stderr.decode("utf-8", "replace").strip()
    if proc.returncode == 0 and "selfcheck OK" in out:
        return f"[deep-research health] {elapsed}s · selfcheck OK · core: {CORE}"
    tail = "\n".join((err or out).splitlines()[-12:])
    return f"[deep-research health] {elapsed}s · selfcheck FAILED (rc={proc.returncode})\n{tail}"


if __name__ == "__main__":
    mcp.run()
