#!/usr/bin/env python3
"""A closure's body edited in its file lands by `sync`, once, and a save that
changes the closure's captures, parameters or return is left out alone: the
rest of the save lands (Jimmy, 2026-11-29; the research's eighteenth round).

    tests/running/closures_sync.py         (compiler from $COIL, else `coil`)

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
(import "coil.var" :use [Var var-static])

(defstruct Box [(w i64) (h i64)])

(def the-box (var-static Box (Box :w 2 :h 3)))

(import "coil.primitive" :as primitive)
(import "coil.closure" :use [defclosure])
(defclosure adder [(n i64)] [(x i64)] i64 (+ n x))
(def c (Var :cell (primitive/alloc-static (ptr adder))))
(defn link [] (-> i64) (primitive/store! (.cell c) (adder-new 5)) 0)
(defn run [] (-> i64) (adder-call (primitive/load (.cell c)) 10))

(defn width [] (-> i64) (.w (.cell the-box)))

(defn height [] (-> i64) (.h (.cell the-box)))

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

OLD = "(defclosure adder [(n i64)] [(x i64)] i64 (+ n x))"


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     {seen[-1200:]}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        app = work / "app.coil"
        app.write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        built = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if built.returncode != 0:
            print(f"FAIL the program builds\n{built.stdout}{built.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                port = work / ".nrepl-port"
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()), timeout=120)

            def value(expr: str) -> str:
                return client.eval(expr, ns="app").get("value", "")

            def sync() -> str:
                return client.request(op="sync").get("value", "")

            check("a closure is made", value("(link)") == "0", value("(link)"))
            check("and runs its body", value("(run)") == "15", value("(run)"))
            app.write_text(APP.replace(OLD, "(defclosure adder [(n i64)] [(x i64)] i64 (* n x))"))
            said = sync()
            check("a save of its body redefines it", "(redefined adder--live-body)" in said, said)
            check("and the closure made before runs it", value("(run)") == "50", value("(run)"))
            said = sync()
            check("the same save again sends nothing", said == "()", said)
            edited = APP.replace(OLD, "(defclosure adder [(n i64)] [(x i64)] i64 (* n x))")
            app.write_text(edited.replace("(defclosure adder [(n i64)]", "(defclosure adder [(n i32)]")
                                 .replace("(.h (.cell the-box)))", "(+ 1 (.h (.cell the-box))))"))
            said = sync()
            check("a save that retypes a capture leaves the closure out", "(pending" in said and "adder" in said
                  and "given other captures" in said, said)
            check("and lands the rest of it", value("(height)") == "4", value("(height)"))
            check("and the closure runs as it was", value("(run)") == "50", value("(run)"))
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"closures sync: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
