#!/usr/bin/env python3
"""A live program edits only from the compiler state its own build wrote.

    tests/running/state.py                 (compiler from $COIL, else `coil`)

Builds one program twice. Started with its own state it answers; started with
the other build's state, or with none, every `eval` is refused as
`state-unavailable` with the reason, and the program keeps running.
Exit 0 when all three hold.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import nrepl  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")


def ask(work: Path, state: str) -> dict:
    process = subprocess.Popen([str(work / "first")], cwd=work, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, text=True,
                               env=dict(os.environ, LIVE_STATE=state))
    try:
        client = nrepl.Client(int(process.stdout.readline()))
        reply = client.eval("(answer)", ns="app")
        again = client.eval("(answer)", ns="app")
        client.close()
        assert reply.get("status") == again.get("status"), (reply, again)
        return reply
    finally:
        process.stdin.close()
        process.wait(timeout=10)


def main() -> int:
    failures = []
    with tempfile.TemporaryDirectory(prefix="live-state-") as raw:
        work = Path(raw)
        (work / "app.coil").write_text('(module app) (import "live")\n(defn answer [] (-> i64) 42)\n')
        shutil.copy(HERE / "serve.coil", work / "serve.coil")
        environment = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        for name in ("first", "second"):
            subprocess.run([COIL, "build", str(work / "serve.coil"), "-o", str(work / name),
                            "--emit-state", str(work / f"{name}.state"), "--quiet"],
                           cwd=work, env=environment, check=True, capture_output=True, timeout=600)
        own = ask(work, "first.state")
        if own.get("value") != "42":
            failures.append(f"FAIL with its own state the program answered {own}")
        other = ask(work, "second.state")
        if other.get("ex") != "state-unavailable" or "another build" not in other.get("err", ""):
            failures.append(f"FAIL with another build's state the program answered {other}")
        none = ask(work, "missing.state")
        if none.get("ex") != "state-unavailable" or "missing.state" not in none.get("err", ""):
            failures.append(f"FAIL with no state the program answered {none}")
    for failure in failures:
        print(failure)
    print(f"state: 3 checks, {len(failures)} failed")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
