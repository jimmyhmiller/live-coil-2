#!/usr/bin/env python3
"""Code an edit or an expression retired is not given back while a thread may be
running it (research round 52):

- an edit's migration, which the submission after it retires, takes a while as
  expressions compile: it goes on to its end (one that would wait on a paused
  function is refused);
- a thread of the program waits in a function, on a paused one it calls, while
  the function is defined again and edits and expressions follow: it goes on in
  the code it was in;
- an expression that waits so goes on too.

    tests/running/reclaim_running.py         (compiler from $COIL, else `coil`)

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
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])
(def mark (Var :cell (primitive/alloc-static i64)))
(defn add [(n i64)] (-> i64) (primitive/store! (.cell mark) (+ (primitive/load (.cell mark)) n)) 0)
(defn nap [(ms i64)] (-> i64) (match (time/Duration::millis ms) (Ok [d] (do (time/sleep d) 0)) (Err [_] 0)))
(defn marked [] (-> i64) (primitive/load (.cell mark)))
(defstruct Box [(n i64)])
(def box (var-static Box (Box :n 7)))
(defn f [] (-> i64) 1)
(defn g [] (-> i64) (+ (f) 1))
(def go (Var :cell (primitive/alloc-static i64)))
(defn work [] (-> i64) (let [x (g)] (add (* 100 x)) x))
(defn turn [] (-> i64) (when (= (primitive/load (.cell go)) 1) (primitive/store! (.cell go) 0) (work) 0) 0)
(defn other [] (-> i64) 1)
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop (live/steady (turn)) (match (time/Duration::millis 5) (Ok [d] (time/sleep d)) (Err [_] 0)))
  0)
"""

PAUSES = "(defn f [(x i64)] (-> i64) x)"
FREES = "(defn f [] (-> i64) 1)\n(defn g [] (-> i64) (+ (f) 1))"


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[:1000]!r}")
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
        program = None

        def start() -> int:
            nonlocal program
            stop()
            port_file = work / ".nrepl-port"
            port_file.unlink(missing_ok=True)
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            return int(port_file.read_text().strip())

        def stop() -> None:
            if program is not None:
                program.kill()
                program.wait()

        def value(c, code: str) -> str:
            try:
                r = c.eval(code, ns="app", seconds=30)
            except OSError as error:
                return f"NO REPLY ({error}), program exit {program.poll()}"
            return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

        def churn(c, edits: bool) -> None:
            for i in range(15):
                value(c, f'(len "{i}-{"Z" * 200}")')
                if edits:
                    value(c, f'(defn other [] (-> i64) (len "{i}-{"Y" * 200}"))')

        def settled(c, want: str) -> str:
            end = time.monotonic() + 15
            while value(c, "(marked)") != want and time.monotonic() < end and program.poll() is None:
                time.sleep(0.1)
            return value(c, "(marked)")

        try:
            # an edit's migration
            port = start()
            a, b = nrepl.Client(port, timeout=60), nrepl.Client(port, timeout=60)
            value(b, "(other)")
            turns = " ".join("(nap 100) (add 1)" for _ in range(20))
            editing = a.send(op="eval", ns="app",
                             code=f"(defstruct Box [(n i64) (m i64 :default 5)])\n(live/migrate (do {turns} (add 1000) 0))")
            time.sleep(0.6)
            # each compiles now, and runs once the migration has ended
            sent = [b.send(op="eval", ns="app", code=f'(len "{i}-{"Z" * 200}")') for i in range(6)]
            reply, answered = None, 0
            try:
                while reply is None:
                    m = a.receive()
                    if m.get("id") == editing and "status" in m:
                        reply = m
                while answered < len(sent):
                    m = b.receive()
                    if m.get("id") in sent and "status" in m:
                        answered += 1
            except OSError:
                pass
            check("an edit whose migration takes a while lands, as expressions compile",
                  reply is not None and "(changed Box)" in reply.get("value", ""), (reply, program.poll()))
            check("the expressions run after it", answered == len(sent), (answered, program.poll()))
            check("and the migration ran to its end", program.poll() is None and value(b, "(marked)") == "1020",
                  program.poll())

            # a thread of the program, in a function that is then defined again
            c = nrepl.Client(start(), timeout=60)
            value(c, "(defn work [] (-> i64) (let [x (g)] (add (* 10 x)) x))")
            said = value(c, PAUSES)
            check("an edit pauses g", "(paused g" in said, said)
            value(c, "(do (primitive/store! (.cell go) 1) 0)")
            time.sleep(0.5)
            said = value(c, "(defn work [] (-> i64) 0)")
            check("the function a thread waits in is defined again", "(redefined work)" in said, said)
            churn(c, edits=True)
            said = value(c, FREES)
            check("g is defined again", "(redefined g)" in said, said)
            seen = settled(c, "20")
            check("the thread goes on in the code it was in", seen == "20" and program.poll() is None, (seen, program.poll()))

            # an expression
            c = nrepl.Client(start(), timeout=60)
            value(c, PAUSES)
            r = c.eval("(do (add (* 3 (g))) (add 1000) 0)", ns="app", seconds=30)
            check("an expression waits on g, its client told", r.get("ex") == "paused", r)
            churn(c, edits=True)
            said = value(c, FREES)
            check("g is defined again", "(redefined g)" in said, said)
            seen = settled(c, "1006")
            check("the expression goes on to its end", seen == "1006" and program.poll() is None, (seen, program.poll()))
        finally:
            stop()
    print(f"reclaim running: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
