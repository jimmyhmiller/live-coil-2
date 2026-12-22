#!/usr/bin/env python3
"""A function value the program keeps, and an edit that lays out anew a type
its function takes or returns (research round 58). The value points at code
compiled for the type as it was, and what calls it passes it, or makes room
for, the type as it is: a stored function that returned the struct crashed the
program, and one called with it by value, as C passes it, answered garbage.

- a struct a function takes is passed by reference: the edit lands, and the
  value calls the function as it is;
- one it returns, or takes by value, refuses the edit, with the program as it
  was, and says which global holds the value, also of one in a struct, a list
  or an option;
- a migration that uses that global lands it; another does not; and so does
  `(live/unreached P)`, or the value cleared first;
- a pointer to the struct, taken or returned, is as it was.

    tests/running/function_values.py         (compiler from $COIL, else `coil`)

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

REFERENCE = """(def held (var-static (fnptr (cc/NativeCc::C) [(ref P)] i64) (primitive/fnptr-of y-of)))
(defn use [] (-> i64) (primitive/call-ptr (get held) (load (.cell p))))"""
BY_VALUE = """(def held (var-static (fnptr (cc/NativeCc::C) [P] i64) (primitive/fnptr-of y-of)))
(defn use [] (-> i64) (primitive/call-ptr (get held) (load (.cell p))))"""
RETURNED = """(def held (var-static (fnptr (cc/NativeCc::C) [i64] P) (primitive/fnptr-of make)))
(defn use [] (-> i64) (.y (primitive/call-ptr (get held) 1)))"""
POINTER = """(def held (var-static (fnptr (cc/NativeCc::C) [(ptr P)] (ptr P)) (primitive/fnptr-of there)))
(defn use [] (-> i64) (.y (primitive/call-ptr (get held) (.cell p))))"""
IN_STRUCT = """(defstruct Holder [(n i64) (f (fnptr (cc/NativeCc::C) [i64] P))])
(def held (var-static Holder (Holder :n 3 :f (primitive/fnptr-of make))))
(defn use [] (-> i64) (.y (primitive/call-ptr (.f (.cell held)) 1)))"""
IN_LIST = """(def held (Var :cell (primitive/alloc-static (ArrayList (fnptr (cc/NativeCc::C) [i64] P)))))
(defn use [] (-> i64)
  (do (when (= (primitive/cast i64 (.data (.cell held))) 0)
        (primitive/store! (.cell held) (ArrayList::new [(fnptr (cc/NativeCc::C) [i64] P)] (malloc-allocator)))
        (push! (.cell held) (primitive/fnptr-of make))
        0)
      (.y (primitive/call-ptr (primitive/load (primitive/index (.data (.cell held)) 0)) 1))))"""
IN_OPTION = """(def held (var-static (Option (fnptr (cc/NativeCc::C) [i64] P)) (Some (primitive/fnptr-of make))))
(defn use [] (-> i64) (match (load (.cell held)) (Some [f] (.y (primitive/call-ptr f 1))) (None [] -1)))"""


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

    refused = (LAID_OUT, "ERR needs-migration", "`app.held` holds a function value", "`app.P` by value")
    run("a struct taken", REFERENCE, [("(use)", "2"), (LAID_OUT, "(changed P)"), ("(use)", "2"),
                                      ("(defn y-of [(v P)] (-> i64) (+ 10 (.y v)))", "(redefined y-of)"), ("(use)", "12")])
    run("a pointer taken and returned", POINTER, [("(use)", "2"), (LAID_OUT, "(changed P)"), ("(use)", "2")])
    run("a struct taken by value", BY_VALUE, [("(use)", "2"), refused, ("(use)", "2")])
    run("a struct returned, in a struct", IN_STRUCT, [("(use)", "2"), refused, ("(use)", "2")])
    run("a struct returned, in a list", IN_LIST, [("(use)", "2"), refused, ("(use)", "2")])
    run("a struct returned, in an option", IN_OPTION, [
        ("(use)", "2"), refused, ("(use)", "2"),
        ("(do (primitive/store! (.cell held) (None [(fnptr (cc/NativeCc::C) [i64] P)])) 0)", "0"), (LAID_OUT, "(changed P)"),
        ("(use)", "-1")])
    run("a struct returned", RETURNED, [
        ("(use)", "2"), refused, ("(use)", "2"),
        (LAID_OUT + "\n(live/migrate (set! (.x (.cell p)) 4))", *refused[1:]), ("(use)", "2"),
        (LAID_OUT + "\n(live/migrate (primitive/store! (.cell held) (primitive/fnptr-of make)))", "(changed P)", "(migrated)"),
        ("(use)", "2"),
        ("(defn make [(k i64)] (-> P) (P :x k :y (+ k 5)))", "(redefined make)"), ("(use)", "6")])
    run("a struct returned, not read again", RETURNED, [("(use)", "2"), (LAID_OUT + "\n(live/unreached P)", "(changed P)")])

    print(f"function values: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
