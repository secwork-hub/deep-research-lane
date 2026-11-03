#!/usr/bin/env python3
"""Runs the core selfcheck and the two things it cannot see from inside.

The selfcheck is the real suite: cascade order, fence escape, truncation
markers, SSRF gate, provenance. This file makes it runnable from CI and adds
the CLI-level checks — that `--selfcheck` answers, and that a missing model
endpoint fails loudly instead of sending a request into the void.
"""

import importlib.util
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORE = os.path.join(ROOT, "deep_research.py")
NO_CONFIG = os.path.join(ROOT, "does-not-exist.json")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  <- {detail}"))
    if not ok:
        failures.append(name)


def run(args, env=None):
    e = dict(os.environ)
    e["PYTHONIOENCODING"] = "utf-8"
    e["PYTHONUTF8"] = "1"
    e["DR_CONFIG"] = NO_CONFIG
    if env:
        e.update(env)
    return subprocess.run(
        [sys.executable, CORE, *args], cwd=ROOT, capture_output=True, env=e, timeout=300
    )


# 1. Selfcheck passes with no configuration at all: the invariants are offline.
proc = run(["--selfcheck"])
check(
    "selfcheck passes without a config file",
    proc.returncode == 0 and b"selfcheck OK" in proc.stdout,
    proc.stderr.decode("utf-8", "replace")[-400:],
)

# 2. A missing model endpoint is a clear error, not a request to nowhere.
proc = run(["what is HTTP/3?", "--max-rounds", "1"], env={"DR_MODEL_URL": ""})
err = proc.stderr.decode("utf-8", "replace")
check(
    "missing model endpoint fails with a readable message",
    proc.returncode != 0 and "model_url" in err,
    err[-400:],
)

# 3. The cascade is the documented one, and a retired rung stays retired.
spec = importlib.util.spec_from_file_location("dr_core", CORE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
names = tuple(n for n, _ in mod._cascade(["q"], "k", "objective"))
check("cascade order is the documented one", names == mod.CASCADE_ORDER, str(names))
check("no retired rung came back", "apinex" not in names, str(names))

# 4. A lane without a key fails fast instead of sending an empty credential.
try:
    mod.search("", ["q"], "objective")
    check("parallel lane refuses an empty key", False, "no exception raised")
except RuntimeError as exc:
    check("parallel lane refuses an empty key", "no key" in str(exc), str(exc))

# 5. The provenance check reads the source list the way models write it.
#    It used to match only a bare "[1]" at line start, so a list written as
#    "* [1] RFC 9114" read as empty and every cited number looked dangling.
LISTED = "\n\n### Sources\n\n* [1] RFC 9114 — https://a\n* [2] CF — https://b\n"
check(
    "provenance accepts a bulleted source list",
    mod._citation_gaps("text [1] and [2]" + LISTED) == [],
    str(mod._citation_gaps("text [1] and [2]" + LISTED)),
)
check(
    "provenance still catches a dangling citation",
    mod._citation_gaps("text [1] and [2]\n\n### Sources\n\n* [1] RFC — https://a\n") == ["2"],
    str(mod._citation_gaps("text [1] and [2]\n\n### Sources\n\n* [1] RFC — https://a\n")),
)
check(
    "provenance still catches a hole in the numbering",
    mod._source_holes("text [1] and [3]\n\n### Sources\n\n* [1] a\n* [3] c\n") == ["2"],
    str(mod._source_holes("text [1] and [3]\n\n### Sources\n\n* [1] a\n* [3] c\n")),
)

# 6. The run budget caps a single page, not only the round boundary.
#    A round that starts a second before the budget would otherwise run its
#    whole browser timeout and die on the client's ceiling instead of returning
#    a partial answer.
mod._set_deadline(2)
time.sleep(0.05)
capped = mod._page_budget()
mod._set_deadline(None)
check("the run budget caps one page", 0 < capped <= 2, str(capped))
check(
    "without a budget a page keeps its own limit",
    mod._page_budget() == mod.PAGE_BUDGET,
    str(mod._page_budget()),
)

print()
print(f"FAILURES={len(failures)}")
sys.exit(1 if failures else 0)
