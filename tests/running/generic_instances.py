#!/usr/bin/env python3
"""A function value the program keeps of an instance of a generic, made by an
expression (research round 63), calls the generic as it is: redefined, and once
the type the instance is made for is laid out anew, for which its code is
compiled again.

Coil ce048b48 gives a generic's instance other storage of its own when its type is
laid out anew (bugs/static_instance), so the value goes on in the code it had; the
reference is right.

    tests/running/generic_instances.py         (compiler from $COIL, else `coil`)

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

LAID_OUT = "(defstruct P [(z i64 :default 77) (x i64) (y i64)])"

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.alloc" :use [malloc-allocator])
(import "coil.arraylist" :use *)
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.var" :use [Var var-static])

(defstruct P [(x i64) (y i64)])
(def p (var-static P (P :x 1 :y 2)))

(defn y-of [(v P)] (-> i64) (.y v))
(defn make [(k i64)] (-> P) (P :x k :y (+ k 1)))
(defn there [(v (ptr P))] (-> (ptr P)) v)
;globals

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

def main() -> int:
    failures = []

    def run(what: str, held: str, steps) -> None:
        """STEPS of a program that holds HELD: each a form and what its reply has."""

        def check(said: str, ok: bool, seen) -> None:
            print(("ok   " if ok else "FAIL ") + what + ": " + said)
            if not ok:
                print(f"     got {str(seen)[-1200:]!r}")
                failures.append(what)

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "app.coil").write_text(APP.replace(";globals", held))
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
            build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            if build.returncode != 0:
                check("builds", False, build.stdout + build.stderr)
                return
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=120)
                for code, *wanted in steps:
                    r = client.eval(code, ns="app")
                    said = r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
                    ok = said == wanted[0] if code == "(use)" else all(w in said for w in wanted)
                    check(f"{code[:60]!r} answers {wanted}", ok, said)
                client.close()
            except (OSError, EOFError) as error:
                check("the program goes on", False, (repr(error), program.poll()))
            finally:
                program.kill()
                program.wait()

    run("an expression's instance of a generic", """(defn keep [T] [(v (ptr T)) (n i64)] (-> i64) n)
(def held (var-static (fnptr (cc/NativeCc::C) [(ptr P) i64] i64) (primitive/fnptr-of first-of)))
(defn first-of [(v (ptr P)) (n i64)] (-> i64) -1)
(defn use [] (-> i64) (primitive/call-ptr (get held) (.cell p) 5))""", [
        ("(use)", "-1"), ("(do (primitive/store! (.cell held) (primitive/fnptr-of keep [P])) 0)", "0"), ("(use)", "5"),
        ("(defn other [] (-> i64) 1)", "(defined other)"), (LAID_OUT, "(changed P)"), ("(use)", "5"),
        ("(defn keep [T] [(v (ptr T)) (n i64)] (-> i64) (+ n 100))", "(redefined keep)"), ("(use)", "105")])

    run("an instance whose code depends on the layout", """(defn step [T] [(v (ptr T)) (n i64)] (-> i64) (- (primitive/cast i64 (primitive/index v 1)) (primitive/cast i64 v)))
(defn first-of [(v (ptr P)) (n i64)] (-> i64) -1)
(def held (var-static (fnptr (cc/NativeCc::C) [(ptr P) i64] i64) (primitive/fnptr-of first-of)))
(defn use [] (-> i64) (primitive/call-ptr (get held) (.cell p) 5))""", [
        ("(do (primitive/store! (.cell held) (primitive/fnptr-of step [P])) 0)", "0"), ("(use)", "16"),
        (LAID_OUT, "(changed P)"), ("(use)", "24")])

    print(f"generic instances: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
