#!/usr/bin/env python3
"""A thread's entry or a callback (a `defn*` with a calling convention of its
own) that calls a live function outside every region is warned of as the
program is built, and by `coil check`: an edit can land while that call runs,
and what it writes to a global the edit builds again is lost (Jimmy,
2026-11-29; the research's eighth round).

    tests/running/outside.py               (compiler from $COIL, else `coil`)

Each program is built with its state, as a live program is, and checked:

- a loop that calls the live function with no region: warned of, at the call;
- one that calls it between regions, through a `defn*` of the program's:
  warned of, at the call in that `defn*`;
- one that calls it inside `live/blocking`, which leaves the region: warned of;
- one that calls a live method with no region: warned of, naming the method,
  and one that calls it through a trait object, naming the trait's;
- one that calls it inside `live/steady`: not warned of;
- a closure made outside a region: warned of, as its `NAME-new` is live.

A warning is not an error: each builds. Exit 0 when all hold.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

COIL = os.environ.get("COIL") or shutil.which("coil")

HEAD = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])

(defstruct Point [(x i64) (y i64)])
(def kept (var-static Point (Point :x 3 :y 4)))
(defn* nap [(ms i64)] (-> i64)
  (match (time/Duration::millis ms)
    (Ok [d] (match (time/sleep d) (Ok [_] 0) (Err [_] 0)))
    (Err [_] 0)))
(defn step [] (-> i64) (set! (.x (.cell kept)) (+ (.x (.cell kept)) 1)) 0)
(defn* main [] (-> i64) 0)
"""

PROGRAMS = {
    "a loop with no region": ("""
(defn* work :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (loop (step) (nap 1))
  argument)
""", True),
    "a call between regions, through a defn*": ("""
(defn* rest [] (-> i64) (step) (nap 1))
(defn* work :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (loop (live/steady (step)) (rest))
  argument)
""", True),
    "a call inside live/blocking": ("""
(defn* work :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (loop (live/steady (live/blocking (do (nap 1) (step)))) (nap 1))
  argument)
""", True),
    "a live method called with no region": ("""
(impl Point (bump [(p (ptr Point))] (-> i64) (step)))
(defn* work :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (loop (Point::bump (.cell kept)) (nap 1))
  argument)
""", "live: `app.Point::bump` is live"),
    "a live trait method called through a trait object with no region": ("""
(deftrait Steps [Self] (go [(s (ptr Self))] (-> i64)))
(impl Steps Point (go [(s (ptr Point))] (-> i64) (step)))
(defn* work :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (let [d (primitive/make-dyn Steps (.cell kept))]
    (loop (go d) (nap 1)))
  argument)
""", "live: `app.Steps::go` is live"),
    "a live closure called with no region": ("""
(import "coil.closure" :use [defclosure])
(defclosure stepper [(by i64)] [(z i64)] i64 (step))
(defn* work :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (let [c (stepper-new 1)] (loop (stepper-call c 0) (nap 1)))
  argument)
""", "live: `app.stepper--live-body` is live"),
    # a closure is made by a live function, `NAME-new` (Jimmy, 2026-11-29: an edit
    # that lays its environment out anew while it runs would leave it as it was)
    "a live closure made outside a region and called inside one": ("""
(import "coil.closure" :use [defclosure])
(defclosure stepper [(by i64)] [(z i64)] i64 (step))
(defn* work :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (let [c (stepper-new 1)] (loop (live/steady (stepper-call c 0)) (nap 1)))
  argument)
""", "live: `app.stepper-new` is live"),
    "a call inside live/steady": ("""
(defn* work :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (loop (live/steady (step)) (nap 1))
  argument)
""", False),
}

WARNING = "live: `app.step` is live, and `work` (a thread's entry or a callback"


def compile_with(source: str, command: list) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(source)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        return subprocess.run([COIL] + command, cwd=work, env=env,
                              capture_output=True, text=True, timeout=900)


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     {seen[-1500:]}")
            failures.append(what)

    for what, (body, expected) in PROGRAMS.items():
        source = HEAD + body
        # True: the warning of `step`; a text: a warning that starts so
        warned = expected is not False
        # False: no warning of a call outside every region at all
        wanted = WARNING if expected is True else (expected or "outside every region")
        built = compile_with(source, ["build", "app.coil", "-o", "app", "--emit-state", "app.state"])
        said = built.stdout + built.stderr
        check(f"{what}: builds", built.returncode == 0, said)
        check(f"{what}: {'is' if warned else 'is not'} warned of as it is built",
              (wanted in said) == warned, said)
        looked = compile_with(source, ["check", "app.coil"])
        said = looked.stdout + looked.stderr
        check(f"{what}: {'is' if warned else 'is not'} warned of by `coil check`",
              looked.returncode == 0 and (wanted in said) == warned, said)
    print(f"outside: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
