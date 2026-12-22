#!/usr/bin/env python3
"""Closures made and given back all the time, by a thread inside its regions and
by one outside every region (warned of as it is built), while edits lay their
environment out anew: the edit's pass over the closure's objects holds the
closures' lock, so none is given back under it, and nothing faults; the
thread inside its regions reads every closure right (research round 23).

    tests/running/closures_churn.py         (compiler from $COIL, else `coil`)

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
(import "coil.thread" :as thread)
(import "coil.cc" :as cc)
(import "coil.var" :use [Var var-static])
(import "coil.closure" :use [defclosure])

(defstruct Point [(x i64) (y i64)])
(defclosure shift [(p Point)] [(d i64)] i64 (+ (.x p) (* 10 (.y p)) d))
(defn make-shift [] (-> (ptr shift)) (shift-new (Point :x 3 :y 4)))

(def bad-in (Var :cell (primitive/alloc-static i64)))
(def n-in (Var :cell (primitive/alloc-static i64)))
(def n-out (Var :cell (primitive/alloc-static i64)))
(defn once [(bad (ptr i64)) (n (ptr i64))] (-> i64)
  (let [c (make-shift)
        v (shift-call c 100)]
    (when (not (= v 143)) (primitive/store! bad (+ (primitive/load bad) 1)) 0)
    (primitive/store! n (+ (primitive/load n) 1))
    (shift-free c)))
(def ignored (Var :cell (primitive/alloc-static i64)))
(defn churn-out [] (-> i64) (once (.cell ignored) (.cell n-out)))
(defn churn-in [] (-> i64) (once (.cell bad-in) (.cell n-in)))
(defn bad-now [] (-> i64) (primitive/load (.cell bad-in)))
(defn made-in [] (-> i64) (primitive/load (.cell n-in)))
(defn made-out [] (-> i64) (primitive/load (.cell n-out)))

(defn* outside :cc (cc/NativeCc::C) [(argument (ptr i8))] (-> (ptr i8))
  (loop (churn-out))
  argument)

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (let [(mut w) (primitive/zeroed thread/Thread)]
    (thread/Thread::spawn (mut w) (primitive/fnptr-of outside) (primitive/cast (ptr i8) 0))
    0)
  (loop (live/steady (churn-in)))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     {seen[-1500:]}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        built = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        said = built.stdout + built.stderr
        if built.returncode != 0:
            print(f"FAIL the program builds\n{said}")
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

            def value(code: str) -> str:
                r = client.eval(code, ns="app")
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            time.sleep(0.3)
            for flip in range(30):
                front = "(z i64 :default 9) " if flip % 2 == 0 else ""
                said = value(f"(defstruct Point [{front}(x i64) (y i64)])")
                if "(changed Point)" not in said or program.poll() is not None:
                    check(f"an edit lays Point out anew ({flip})", False, said)
                    break
            check("thirty edits land, and the program lives", program.poll() is None, str(program.poll()))
            check("the thread inside its regions read every closure right", value("(bad-now)") == "0",
                  value("(bad-now)"))
            check("both threads made closures throughout",
                  int(value("(made-in)") or 0) > 1000 and int(value("(made-out)") or 0) > 1000,
                  value("(made-in)") + " " + value("(made-out)"))
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"closures churn: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
