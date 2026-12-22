#!/usr/bin/env python3
"""What follows an edit that has landed, to compute constants again with the functions
it defined, waits for the program as the edit did (research round 71). A thread stays
inside its region for longer than an edit holds the compiler for, so each such
submission has to stand aside: it was given up, and the constant left with the old
function's value. An interrupt stops the wait, and what it is answered is true.

    tests/running/follow_waits.py     (compiler from $COIL, else `coil`)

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

            def saved_as(text: str, **more) -> str:
                app.write_text(text)
                return c.request(op="sync", seconds=60, **more).get("value", "")

            # the thread is inside its region for longer than an edit waits with the
            # compiler, and outside for 2 ms
            value("(do (primitive/store! (.cell slow) 700) 0)")
            for i in range(3):
                said = value(f"(defn f [] (-> i64) {i + 1})\n(const Q{i} (comptime (* 10 (f))))")
                check(f"a constant sent with the function it calls is computed with that ({i})",
                      f"(defined Q{i})" in said and "not-computed" not in said and value(f"(+ 0 Q{i})") == str(10 * (i + 1)),
                      (said, value(f"(+ 0 Q{i})")))
            said = value("(defn g [] (-> i64) 5)\n(const R (comptime (total 4)))")
            check("one that calls nothing the edit defines is defined", "(defined R)" in said and "not-computed" not in said
                  and value("(+ 0 R)") == "6", said)
            said = value("(const S1 (comptime (+ 1 (f))))\n(const S2 (comptime (+ S1 (f))))\n(defn f [] (-> i64) 20)")
            check("and constants computed from each other", "not-computed" not in said and value("(+ S1 S2)") == "62",
                  (said, value("(+ 0 S1)"), value("(+ 0 S2)")))

            # by a save, with the file's own
            text = APP.replace("(defn g [] (-> i64) 0)", "(defn g [] (-> i64) 0)\n(const T (comptime (g)))")
            saved_as(text)
            said = saved_as(text.replace("(defn g [] (-> i64) 0)", "(defn g [] (-> i64) 8)"))
            check("and by a save", "not-computed" not in said and value("(+ 0 T)") == "8", (said, value("(+ 0 T)")))

            # others go on meanwhile: two clients send such edits at once
            two = nrepl.Client(int(port_file.read_text().strip()), timeout=60)
            for i in range(3):
                a = c.send(op="eval", ns="app", code=f"(defn f [] (-> i64) {i + 50})\n(const U{i} (comptime (f)))")
                b = two.send(op="eval", ns="app", code=f"(defn h{i} [] (-> i64) {i})\n(defn g [] (-> i64) {i + 70})\n(const V{i} (comptime (g)))")
                got = []
                for client, sent in ((c, a), (two, b)):
                    while True:
                        m = client.receive()
                        if m.get("id") == sent and "status" in m:
                            got.append(m.get("value", "ERR " + m.get("err", "")))
                            break
                seen = value(f"(+ (* 1000 U{i}) V{i})")
                check(f"two at once ({i})", "not-computed" not in "".join(got) and seen == str(1000 * (i + 50) + i + 70), (got, seen))
            two.close()

            # an interrupt, whenever it comes: the edit is not in and it says so, or it is,
            # and what is not computed is said
            wrong, kinds = [], {}
            for i in range(16):
                value("(defn f [] (-> i64) 0)")
                reply, stop = interrupted_at(0.2 * i, op="eval", ns="app", code=f"(defn f [] (-> i64) {i + 1})\n(const W{i} (comptime (f)))")
                status, answer = (stop or {}).get("status", []), (reply or {}).get("value", "")
                landed, computed = value("(f)") == str(i + 1), value(f"(+ 0 W{i})") == str(i + 1)
                kind = ("stopped" if "interrupted" in (reply or {}).get("status", []) else "not computed" if "not-computed" in answer else "whole",
                        "done" if status == ["done"] else "mismatch" if "interrupt-id-mismatch" in status else str(status))
                kinds[kind] = kinds.get(kind, 0) + 1
                if not ((kind == ("stopped", "done") and not landed) or (kind == ("not computed", "done") and landed and not computed)
                        or (kind == ("whole", "mismatch") and landed and computed)):
                    wrong.append((i, kind, landed, computed, reply))
            print("    ", kinds)
            check("what an interrupt is answered is true", not wrong, wrong[:3])

            check("the program goes on", value("(+ 1 2)") == "3" and program.poll() is None, program.poll())
        finally:
            program.kill()
            program.wait()
    print(f"follow waits: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
