#!/usr/bin/env python3
"""An expression a client sends that calls a paused function is answered
`paused` at once, and then waits on the function as a thread of the program
does: once the function is defined again it goes on, its defers run, and what
it answers is dropped. An edit that only defines paused functions again lands
while threads are inside their regions, so it lands even while a program
thread waits in its region for a lock the waiting expression holds (Jimmy,
2026-11-29; the research's nineteenth round).

    tests/running/paused_park.py         (compiler from $COIL, else `coil`)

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
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.sync" :as sync)
(import "coil.var" :use [Var var-static])

(def flag (Var :cell (primitive/alloc-static i64)))
(def after (Var :cell (primitive/alloc-static i64)))
(def ticks (Var :cell (primitive/alloc-static i64)))
(def uselock (Var :cell (primitive/alloc-static i64)))
(def mu (Var :cell (primitive/alloc-static sync/Mutex)))

(defn f [] (-> i64) 1)
(defn g [] (-> i64) (+ (f) 1))
(defn setup [] (-> i64) (match (sync/Mutex::init (.cell mu)) (Ok [_] 0) (Err [_] 1)))
(defn arm [] (-> i64) (primitive/store! (.cell uselock) 1) 0)
(defn withdefer [] (-> i64)
  (primitive/store! (.cell flag) 1)
  (defer (primitive/store! (.cell flag) 0))
  (let [v (g)]
    (primitive/store! (.cell after) v)
    v))
(defn locked-g [] (-> i64)
  (match (lock! (.cell mu)) (Ok [_] 0) (Err [_] 0))
  (defer (match (unlock! (.cell mu)) (Ok [_] 0) (Err [_] 0)))
  (g))
(defn flag-now [] (-> i64) (primitive/load (.cell flag)))
(defn after-now [] (-> i64) (primitive/load (.cell after)))
(defn ticks-now [] (-> i64) (primitive/load (.cell ticks)))
(defn tick [] (-> i64)
  (when (= (primitive/load (.cell uselock)) 1)
    (match (lock! (.cell mu)) (Ok [_] 0) (Err [_] 0))
    (match (unlock! (.cell mu)) (Ok [_] 0) (Err [_] 0))
    0)
  (primitive/store! (.cell ticks) (+ (primitive/load (.cell ticks)) 1))
  0)

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (live/steady (tick))
    (match (time/Duration::millis 5)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     {seen[-1200:]}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        built = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if built.returncode != 0:
            print(f"FAIL the program builds\n{built.stdout}{built.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                port = work / ".nrepl-port"
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()), timeout=60)

            def ev(code: str) -> dict:
                return client.eval(code, ns="app")

            def value(code: str) -> str:
                r = ev(code)
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            def until(code: str, wanted: str) -> str:
                seen = ""
                for _ in range(100):
                    seen = value(code)
                    if seen == wanted:
                        break
                    time.sleep(0.05)
                return seen

            check("the lock is made", value("(setup)") == "0", value("(setup)"))
            said = value("(defn f [(x i64)] (-> i64) x)")
            check("an edit to f's signature pauses g", "(paused g" in said, said)

            r = ev("(withdefer)")
            check("an expression that calls g is answered `paused`", r.get("ex") == "paused", str(r))
            check("and says it waits, and goes on once g is defined again",
                  "It waits there" in r.get("err", ""), r.get("err", ""))
            check("its defer has not run: it waits inside the call", value("(flag-now)") == "1",
                  value("(flag-now)"))

            check("the program thread takes the lock in its region", value("(arm)") == "0", value("(arm)"))
            r = ev("(locked-g)")
            check("an expression that holds the lock and calls g is answered `paused`",
                  r.get("ex") == "paused", str(r))
            # the program thread now waits in its region for the lock, and an
            # expression, which has the program to itself, would wait for it
            time.sleep(0.3)

            began = time.monotonic()
            said = value("(defn g [] (-> i64) (+ (f 5) 1))")
            check("an edit that only defines g again lands while the thread is in its region",
                  "(redefined g)" in said and time.monotonic() - began < 20, said)
            check("the waiting expressions go on: the defer ran", until("(flag-now)", "0") == "0",
                  value("(flag-now)"))
            check("and what followed the call ran with the new g", until("(after-now)", "6") == "6",
                  value("(after-now)"))
            first = value("(ticks-now)")
            time.sleep(0.3)
            check("the lock was let go, and the program thread goes on", value("(ticks-now)") != first,
                  f"{first} then {value('(ticks-now)')}")
            check("expressions run", value("(+ 1 2)") == "3", value("(+ 1 2)"))
            check("and call the new g", value("(g)") == "6", value("(g)"))
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"paused park: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
