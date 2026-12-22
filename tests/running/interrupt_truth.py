#!/usr/bin/env python3
"""What an interrupt is answered is true, whenever it comes (research round 50,
live-research's r48/interrupt_truth.py). `done`: the request says it was
interrupted, and an edit landed nothing. `interrupt-id-mismatch`: the request
finished as if nothing was sent. The moment the interrupt is sent is swept
across each of:

- an edit that defines a function again;
- one that lays a struct out anew, with a value of it to build again;
- one that waits for a thread inside its region;
- one that defines a function again, and a constant computed with another (research
  round 71: once it has landed, nothing is left that an interrupt could stop);
- an expression that ends at once, and one that never does;
- a sync, whose form is sent again when asked (`retry`).

An edit stopped as it was about to land leaves nothing half done: sent again,
it lands.

    tests/running/interrupt_truth.py [N]     (compiler from $COIL, else `coil`)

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
N = int(sys.argv[1]) if len(sys.argv) > 1 else 30

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])
(def mark (Var :cell (primitive/alloc-static i64)))
(defn marked [] (-> i64) (primitive/load (.cell mark)))
(defn nap [(ms i64)] (-> i64) (match (time/Duration::millis ms) (Ok [d] (do (time/sleep d) 0)) (Err [_] 0)))
(def slow (Var :cell (primitive/alloc-static i64)))
(defn turn [] (-> i64) (nap (primitive/load (.cell slow))))
(defstruct Box [(n i64)])
(def box (var-static Box (Box :n 7)))
(defn size [] (-> i64) (primitive/sizeof Box))
(defn held [] (-> i64) (.n (.cell box)))
(defn f [] (-> i64) 0)
(defn g [] (-> i64) 0)
(defn total [(n i64)] (-> i64) (let [(mut t) 0] (for [i (range 0 n)] (set! t (+ (load t) i))) (load t)))
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop (live/steady (turn)) (nap 2))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[:1200]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        app = work / "app.coil"
        app.write_text(APP)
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
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=60)

            def value(code: str) -> str:
                r = c.eval(code, ns="app", seconds=60)
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def interrupted_at(delay: float, seconds: float = 60, **message):
                """Send MESSAGE, and an interrupt of it DELAY later: the reply to
                each, None for one that does not come within SECONDS."""
                sent = c.send(**message)
                time.sleep(delay)
                stop = c.send(op="interrupt", **{"interrupt-id": sent})
                got: dict = {}
                end = time.monotonic() + seconds
                while len(got) < 2 and time.monotonic() < end:
                    c.socket.settimeout(max(0.05, end - time.monotonic()))
                    try:
                        m = c.receive()
                    except TimeoutError:
                        break
                    if m.get("id") in (sent, stop) and "status" in m:
                        got[m["id"]] = m
                c.socket.settimeout(60)
                return got.get(sent), got.get(stop)

            def took(**message) -> float:
                began = time.monotonic()
                c.request(**message)
                return time.monotonic() - began

            def sweep(what: str, message, finished, again=None, over: float = 1.3) -> None:
                """MESSAGE of I, interrupted N times across as long as it takes
                and a little more. FINISHED says, of I, whether it was done.
                AGAIN, of I, is what must be so of one sent again, after it."""
                span = max(took(**message(1000 + k)) for k in range(3)) * over
                wrong, stopped, missed = [], 0, 0
                for i in range(N):
                    reply, stop = interrupted_at(span * i / N, **message(i))
                    status = (stop or {}).get("status", [])
                    said = "interrupted" in (reply or {}).get("status", []) or "(cancelled" in (reply or {}).get("value", "")
                    done = finished(i)
                    if status == ["done"]:
                        stopped += 1
                        # an expression's interrupt may come as it ends: it says so
                        ended = "had run to its end" in (reply or {}).get("err", "")
                        if not said or (done and not ended):
                            wrong.append((i, "done", reply, done))
                    elif "interrupt-id-mismatch" in status:
                        missed += 1
                        if said or not done:
                            wrong.append((i, "mismatch", reply, done))
                    else:
                        wrong.append((i, status, reply, done))
                    if not done and again is not None:
                        seen = again(i)
                        if seen is not True:
                            wrong.append((i, "sent again", seen))
                print(f"     {what}: {stopped} stopped, {missed} too late, over {span * 1000:.0f} ms")
                check(f"{what}: what each interrupt is answered is true", not wrong, wrong[:3])
                check(f"{what}: some came in time", stopped > 0, (stopped, missed))

            def define(i: int) -> dict:
                return dict(op="eval", code=f"(defn f [] (-> i64) {i + 1})", ns="app")

            def defined(i: int) -> bool:
                return value("(f)") == str(i + 1)

            def lands(i: int):
                said = value(define(i)["code"])
                return True if "(redefined f)" in said and defined(i) else said

            lands(0)  # the first has the session adopt the program's state
            sweep("an edit", define, defined, lands)

            def with_constant(i: int) -> dict:
                return dict(op="eval", code=f"(defn f [] (-> i64) {i + 1})\n(const Q{i} (comptime (total {i % 50})))", ns="app")

            def both_there(i: int) -> bool:
                n = i % 50
                return value("(f)") == str(i + 1) and value(f"(+ 0 Q{i})") == str(n * (n - 1) // 2)

            def both_land(i: int):
                said = value(with_constant(i)["code"])
                return True if "(redefined f)" in said and "not-computed" not in said and both_there(i) else said

            sweep("an edit with a constant computed with what it leaves as it is", with_constant, both_there, both_land)
            value("(defn f [] (-> i64) 0)")

            # each lays Box out at a size of its own
            def relayout(i: int) -> dict:
                pad = " ".join(f"(p{k} i64 :default {i})" for k in range(i % 5 + 1))
                return dict(op="eval", code=f"(defstruct Box [{pad} (n i64) (tag{i} i64 :default {i})])", ns="app")

            def laid_out(i: int) -> bool:
                return value(f"(.tag{i} (.cell box))") == str(i)

            def lays_out(i: int):
                said = value(relayout(i)["code"])
                return True if "(changed Box)" in said and laid_out(i) else said

            sweep("a struct laid out anew", relayout, laid_out, lays_out)
            check("and its value is as it was", value("(held)") == "7", value("(held)"))

            value("(do (primitive/store! (.cell slow) 120) 0)")
            sweep("an edit that waits for a thread", define, defined, lands)
            value("(do (primitive/store! (.cell slow) 0) 0)")

            sweep("an expression", lambda i: dict(op="eval", code=f"(do (primitive/store! (.cell mark) {i + 1}) {i})", ns="app"),
                  lambda i: value("(marked)") == str(i + 1))

            span = took(op="eval", code="(nap 0)", ns="app") * 1.5
            left = []
            for i in range(N):
                reply, stop = interrupted_at(span * i / N, seconds=10, op="eval", code=f"(do (loop (nap 1)) {i})", ns="app")
                if (stop or {}).get("status") != ["done"] or "interrupted" not in (reply or {}).get("status", []):
                    left.append((i, stop, reply))
                    break
            check("an expression that never ends is stopped, whenever one interrupt of it comes", not left, left)

            def saved(i: int) -> dict:
                app.write_text(APP.replace("(defn g [] (-> i64) 0)", f"(defn g [] (-> i64) {i + 1})"))
                return dict(op="sync")

            def synced(i: int) -> bool:
                return value("(g)") == str(i + 1)

            def retried(i: int):
                said = c.request(op="sync", retry="1", seconds=60).get("value", "")
                return True if synced(i) else said

            value("(do 0)")
            c.request(op="sync", seconds=60)
            sweep("a sync", saved, synced, retried)
            check("the program goes on", value("(+ 1 2)") == "3" and program.poll() is None, program.poll())
        finally:
            program.kill()
            program.wait()
    print(f"interrupt truth: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
