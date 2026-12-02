#!/usr/bin/env python3
"""A thread's place at live's gate goes when the thread ends (research round
46): each expression a client sends runs on a thread of its own, and a
program that serves many keeps only the places of the threads it has, so its
memory does not grow with every expression (coexist: bounded memory).

- after many expressions, as many threads have a place as before them;
- an expression its client stopped (`interrupt`) leaves no place behind;
- nor does one that waited on a paused function and went on once it was
  defined again.

    tests/running/members.py         (compiler from $COIL, else `coil`)

Exit 0 when each holds.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import nrepl  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "live.rt" :as rt)
(import "coil.time" :as time)

(defn f [] (-> i64) 1)
(defn g [] (-> i64) (+ (f) 1))
(defn tick [(n i64)] (-> i64) (+ n 1))
(defn spin [] (-> i64)
  (let [(mut i) 0]
    (loop (set! i (tick (load i)))))
  0)
(defn places [] (-> i64) (rt/members-now))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (live/steady 0)
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[-1500:]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=120)

            def value(code: str) -> str:
                r = c.eval(code, ns="app", seconds=120)
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def places() -> int:
                # the expression that asks has a place itself
                said = value("(places)")
                return int(said) if said.lstrip("-").isdigit() else -1

            # the thread that serves this connection's edits takes a place at
            # its first edit, and keeps it as long as the connection lasts
            said = value("(defn h [] (-> i64) 3)")
            check("an edit lands", "(defined h)" in said, said)
            before = places()
            check("the program's threads have places", before >= 1, before)
            for _ in range(200):
                value("(g)")
            after = places()
            check("after 200 expressions, as many threads have a place as before them",
                  after == before, (before, after))

            sent = c.send(op="eval", code="(spin)", ns="app")
            time.sleep(0.5)
            stop = c.request(op="interrupt", **{"interrupt-id": sent})
            check("an expression that runs on is stopped", stop.get("status") == ["done"], stop)
            deadline = time.monotonic() + 10
            while places() != before and time.monotonic() < deadline:
                time.sleep(0.2)
            check("and leaves no place behind", places() == before, places())

            said = value("(defn f [(x i64)] (-> i64) x)")
            check("an edit to f pauses g", "(paused g" in said, said)
            r = c.eval("(g)", ns="app", seconds=60)
            check("an expression that calls g is told it is paused", r.get("ex") == "paused", r)
            said = value("(defn f [] (-> i64) 1)\n(defn g [] (-> i64) (+ (f) 1))")
            check("f and g defined again land", "(redefined g)" in said, said)
            # it goes on once g is defined again, finishing a moment later
            deadline = time.monotonic() + 10
            while places() != before and time.monotonic() < deadline:
                time.sleep(0.2)
            check("and the expression that waited, gone on and ended, leaves no place behind",
                  places() == before, places())
        finally:
            program.kill()
            program.wait()
    print(f"members: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
