#!/usr/bin/env python3
"""Run the CI job locally, in a throwaway venv.

The pipeline is two commands in a bare python:3.12-slim image. Running them in
the working interpreter proves less than it looks: a stray site-package can
satisfy an import the image would not have. This builds an empty venv, runs the
same two commands there, and exits with the same code the job would.

    python scripts/ci_local.py

No network, no keys, no proxy — the selfcheck is offline by design.
"""

import os
import subprocess
import sys
import tempfile
import venv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPILE = ["-m", "compileall", "-q", "deep_research.py", "lane_probe.py", "mcp_server.py"]
TESTS = ["tests/test_selfcheck.py"]
UNITTESTS = ["-m", "unittest", "discover", "-s", "tests", "-p", "test_v*.py", "-v"]


def run(python, args):
    print(f"$ {os.path.basename(python)} {' '.join(args)}")
    proc = subprocess.run([python, *args], cwd=ROOT)
    return proc.returncode


def main():
    with tempfile.TemporaryDirectory(prefix="dr-ci-") as tmp:
        venv.EnvBuilder(with_pip=False, clear=True).create(tmp)
        candidates = [
            os.path.join(tmp, "Scripts", "python.exe"),
            os.path.join(tmp, "Scripts", "python"),
            os.path.join(tmp, "bin", "python"),
            os.path.join(tmp, "bin", "python3"),
        ]
        python = next((p for p in candidates if os.path.exists(p)), None)
        if python is None:
            print("venv built but no interpreter found in it", file=sys.stderr)
            return 1
        print(f"venv: {tmp} (python {sys.version.split()[0]}, no site-packages)")

        code = run(python, COMPILE)
        if code == 0:
            code = run(python, TESTS)
        if code == 0:
            code = run(python, UNITTESTS)

    print()
    print("CI: PASS" if code == 0 else f"CI: FAIL (rc={code})")
    return code


if __name__ == "__main__":
    sys.exit(main())
