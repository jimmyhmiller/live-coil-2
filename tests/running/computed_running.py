#!/usr/bin/env python3
"""What is computed at compile time is edited again and again as what it was computed with
runs (research round 72): a function that constants, and other functions' code, are
computed with, macros, constants whose computing panics, and ones that are cancelled, while
an expression, and the program's own thread, run the code each edit replaces. The compiler
gives back the code it ran at compile time once nothing calls it.

    tests/running/computed_running.py [N]     (compiler from $COIL, else `coil`)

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
(import "coil.cc" :as cc)
(import "coil.var" :use [Var var-static])
(defn nap [(ms i64)] (-> i64) (match (time/Duration::millis ms) (Ok [d] (do (time/sleep d) 0)) (Err [_] 0)))
(defn scale [(n i64)] (-> i64) (* n 1))
(defn table [(n i64)] (-> i64) (let [(mut t) 0] (for [i (range 0 n)] (set! t (+ (load t) (scale i)))) (load t)))
(const T (comptime (table 50)))
(defn doubled [(x Code)] (-> Code) `(* 2 ~x))
(defn pick [] (-> i64) (doubled (+ T 1)))
(defn at-compile-time [] (-> i64) (comptime (table 20)))
(def handler (Var :cell (primitive/alloc-static (ptr i8))))
(defn keep! [] (-> i64) (primitive/store! (.cell handler) (primitive/cast (ptr i8) (fnptr-of scale))) 0)
(defn kept [(n i64)] (-> i64) (primitive/call-ptr (primitive/cast (fnptr (cc/NativeCc::C) [i64] i64) (primitive/load (.cell handler))) n))
(def ticks (var-static i64 0))
(defn slow [(turns i64)] (-> i64)
  (let [(mut t) 0]
    (for [i (range 0 turns)] (set! t (+ (pick) (at-compile-time))) (live/blocking (nap 2)))
    (load t)))
(defn turn [] (-> i64) (do (primitive/store! (.cell ticks) (+ 1 (primitive/load (.cell ticks)))) (slow 3)))
(defn ticked [] (-> i64) (primitive/load (.cell ticks)))
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop (live/steady (turn)) (nap 2))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[:1200]!r}", flush=True)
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
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=120)
            other = nrepl.Client(int(port_file.read_text().strip()), timeout=120)

            def value(code: str) -> str:
                r = c.eval(code, ns="app", seconds=120)
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            replies: dict = {}

            def reply_to(sent: str) -> dict:
                while sent not in replies:
                    m = other.receive()
                    if "status" in m:
                        replies[m.get("id")] = m
                return replies.pop(sent)

            value("(keep!)")
            wrong = []
            for i in range(N):
                k = i % 5 + 1
                # something that runs the code of the edit before, for as long as this one lands
                running = other.send(op="eval", ns="app", code="(slow 60)") if i % 3 == 0 else None
                said = value(f"(defn scale [(n i64)] (-> i64) (* n {k}))\n(const T (comptime (table 50)))\n(defn at-compile-time [] (-> i64) (comptime (table 20)))")
                seen = (value("(+ 0 T)"), value("(pick)"), value("(at-compile-time)"), value("(kept 3)"))
                want = (str(1225 * k), str(2 * (1225 * k + 1)), str(190 * k), str(3 * k))
                if seen != want:
                    wrong.append((i, said, seen, want))
                said = value(f"(defn made{i} [(x Code)] (-> Code) `(+ {i} ~x))\n(defn user{i} [] (-> i64) (made{i} (pick)))")
                if value(f"(user{i})") != str(i + 2 * (1225 * k + 1)):
                    wrong.append((i, said, "a macro's"))
                # one that fails as it is computed, and one that is cancelled
                if i % 4 == 1:
                    said = value("(const BAD (comptime (if (> (table 3) -1) (panic \"no\") 1)))")
                    if "ERR" not in said:
                        wrong.append((i, said, "a panic"))
                if i % 4 == 3:
                    sent = other.send(op="eval", ns="app", code="(const NEVER (comptime (let [(mut n) 0] (loop (set! n (+ (load n) (scale 1))) (when (< (load n) 0) (break))) (load n))))")
                    time.sleep(0.4)
                    other.send(op="interrupt", **{"interrupt-id": sent})
                    m = reply_to(sent)
                    if "interrupted" not in m["status"]:
                        wrong.append((i, m, "not cancelled"))
                if running is not None:
                    m = reply_to(running)
                    if "value" not in m:
                        wrong.append((i, m, "what ran meanwhile"))
            check(f"{N} edits of what is computed, with what they replace running", not wrong, wrong[:3])
            before = int(value("(ticked)"))
            time.sleep(0.5)
            check("the program goes on", program.poll() is None and int(value("(ticked)")) > before, program.poll())
        finally:
            program.kill()
            program.wait()
    print(f"computed running: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
