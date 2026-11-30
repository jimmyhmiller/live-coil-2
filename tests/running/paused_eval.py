#!/usr/bin/env python3
"""An expression a client sends that calls a paused function is answered
`eval-error`, `ex` `paused`, with what the edit that paused it said: the
client does not wait for the function's redefinition, and what the expression
did before the call stays done (it then waits on the function, and finishes
once it is defined again: tests/running/paused_park.py). A thread of the
program that calls it still waits for the redefinition (SPEC.md A1) (Jimmy,
2026-11-29; the research's eighteenth round).

    tests/running/paused_eval.py         (compiler from $COIL, else `coil`)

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
(import "coil.var" :use [Var var-static])

(def hits (Var :cell (primitive/alloc-static i64)))
(def go (Var :cell (primitive/alloc-static i64)))
(def done (Var :cell (primitive/alloc-static i64)))

(defn f [] (-> i64) 1)
(defn g [] (-> i64) (+ (f) 1))
(defn bump [] (-> i64) (primitive/store! (.cell hits) (+ (primitive/load (.cell hits)) 1)) 0)
(defn count [] (-> i64) (primitive/load (.cell hits)))
(defn start [] (-> i64) (primitive/store! (.cell go) 1) 0)
(defn result [] (-> i64) (primitive/load (.cell done)))
(defn tick [] (-> i64)
  (when (= (primitive/load (.cell go)) 1)
    (primitive/store! (.cell go) 0)
    (primitive/store! (.cell done) (g))
    0)
  0)

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (live/steady (tick))
    (match (time/Duration::millis 10)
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

            check("g runs", value("(g)") == "2", value("(g)"))
            said = value("(defn f [(x i64)] (-> i64) x)")
            check("an edit to f's signature pauses g", "(paused g" in said, said)
            for round in range(3):
                began = time.monotonic()
                r = ev("(do (bump) (g))")
                took = time.monotonic() - began
                err = r.get("err", "")
                check(f"an expression that calls g is answered, not left waiting ({round})",
                      took < 20 and "eval-error" in r.get("status", []), f"{took:.1f}s {r}")
                check(f"as `paused` ({round})", r.get("ex") == "paused", str(r))
                check(f"saying what paused g ({round})", "`app.g`, which is paused: (paused g" in err, err)
            check("what the expressions did before the call stays done", value("(count)") == "3",
                  value("(count)"))
            check("the program is not held: another expression runs", value("(+ 1 2)") == "3",
                  value("(+ 1 2)"))
            said = value("(defn other [] (-> i64) 7)")
            check("and an edit lands", "(defined other)" in said, said)
            check("a thread of the program that calls g", value("(start)") == "0", value("(start)"))
            time.sleep(0.5)
            check("waits for g's redefinition", value("(result)") == "0", value("(result)"))
            said = value("(defn g [] (-> i64) (+ (f 5) 1))")
            check("which lands", "(redefined g)" in said, said)
            seen = ""
            for _ in range(100):
                seen = value("(result)")
                if seen == "6":
                    break
                time.sleep(0.05)
            check("and the thread goes on into the new g", seen == "6", seen)
            check("an expression calls the new g", value("(g)") == "6", value("(g)"))
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"paused eval: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
