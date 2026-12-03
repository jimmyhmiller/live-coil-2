#!/usr/bin/env python3
"""A live program edits only from the compiler state its own build wrote.

    tests/running/state.py                 (compiler from $COIL, else `coil`)

Builds one program twice. Started with its own state it answers; started with
the other build's state, or with none, every `eval` is refused as
`state-unavailable` with the reason, and the program keeps running.
So is one that is not whole, as a build that writes it again may leave it for a
moment. What the program read of the file is the system's again once its session
has adopted it or refused it (research round 54): the program does not keep 150
MB for nothing.
A program refused its state looks for it again at its next request: the right
file put there, it answers (research round 55), and refused many times it does
not grow.
Exit 0 when each holds.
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


def resident_mb(pid: int) -> int:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, check=True)
    return int(out.stdout) // 1024


def grown(work: Path, state: str) -> tuple[dict, dict, int]:
    """What the program answers twice, started with STATE, and how many MB it
    has grown by its first answer."""
    process = subprocess.Popen([str(work / "first")], cwd=work, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                               env=dict(os.environ, LIVE_STATE=state))
    try:
        client = nrepl.Client(int(process.stdout.readline()))
        before = resident_mb(process.pid)
        reply = client.eval("(answer)", ns="app")
        after = resident_mb(process.pid)
        again = client.eval("(answer)", ns="app")
        client.close()
        return reply, again, after - before
    finally:
        process.kill()
        process.wait(timeout=10)


def put_right(work: Path, whole: bytes) -> list[str]:
    """What goes wrong as a program is refused its state again and again, and
    is then given it."""
    wrong = []
    put = work / "put.state"
    process = subprocess.Popen([str(work / "first")], cwd=work, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                               env=dict(os.environ, LIVE_STATE="put.state"))
    try:
        client = nrepl.Client(int(process.stdout.readline()))
        missing = client.eval("(answer)", ns="app")
        if missing.get("ex") != "state-unavailable" or "is not at put.state" not in missing.get("err", ""):
            wrong.append(f"FAIL with no state the program answered {missing}")
        shutil.copy(work / "second.state", put)
        other = client.eval("(answer)", ns="app")
        if other.get("ex") != "state-unavailable" or "another build" not in other.get("err", ""):
            wrong.append(f"FAIL then given another build's, it answered {other}")
        before = resident_mb(process.pid)
        for _ in range(40):
            other = client.eval("(answer)", ns="app")
        more = resident_mb(process.pid) - before
        if other.get("ex") != "state-unavailable" or more > 50:
            wrong.append(f"FAIL refused 40 times more it grew by {more} MB, and answered {other}")
        put.write_bytes(whole[:len(whole) // 2])
        half = client.eval("(answer)", ns="app")
        if half.get("ex") != "state-unavailable" or "is not at" in half.get("err", ""):
            wrong.append(f"FAIL then given half of its own, it answered {half}")
        put.write_bytes(whole)
        own = client.eval("(answer)", ns="app")
        if own.get("value") != "42":
            wrong.append(f"FAIL then given its own state, it answered {own}")
        edit = client.eval("(defn answer [] (-> i64) 43)", ns="app")
        own = client.eval("(answer)", ns="app")
        if edit.get("value") != "((redefined answer))" or own.get("value") != "43":
            wrong.append(f"FAIL then edited, it answered {edit}, then {own}")
        client.close()
    finally:
        process.kill()
        process.wait(timeout=10)
    return wrong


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
        whole = (work / "first.state").read_bytes()
        (work / "half.state").write_bytes(whole[:len(whole) // 2])
        (work / "empty.state").write_bytes(b"")
        (work / "large.state").write_bytes(b"x" * (400 << 20))
        size = len(whole) >> 20
        failures += put_right(work, whole)
        del whole
        for state in ("half.state", "empty.state", "large.state"):
            reply, again, more = grown(work, state)
            if reply.get("ex") != "state-unavailable" or again.get("ex") != "state-unavailable":
                failures.append(f"FAIL with {state} the program answered {reply}, then {again}")
            if more > 50:
                failures.append(f"FAIL the program grew by {more} MB for {state}, which it refused")
        # the session's own copy of the state, and what its first compile takes
        # (1.6 of the file's size together); with the file's bytes kept, 2.6
        reply, again, more = grown(work, "first.state")
        if reply.get("value") != "42" or more > size * 2.1:
            failures.append(f"FAIL the program answered {reply} and grew by {more} MB; its state is {size} MB")
    for failure in failures:
        print(failure)
    print(f"state: 16 checks, {len(failures)} failed")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
