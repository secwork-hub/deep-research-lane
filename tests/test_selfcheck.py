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

print()
print(f"FAILURES={len(failures)}")
sys.exit(1 if failures else 0)
