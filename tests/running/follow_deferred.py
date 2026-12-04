#!/usr/bin/env python3
"""A save gives a constant another value, lays a struct out anew and changes a trait. Two
functions that use the struct are left to be compiled when they are called, and the
program's thread calls one of them: it waits for the compiler in the middle of its
region. What follows the edit, to compute the constant, cannot land then: it was given
up, and the constant left as it was (live-research's r71/stuck-old.coil, research
round 71). It waits with the compiler free, so the thread goes on.

    tests/running/follow_deferred.py     (compiler from $COIL, else `coil`)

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
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.var" :use *)
(def pet (Var :cell (primitive/alloc-static (dyn Speak))))
(defn kf [(n i64)] (-> i64) (* n 2))
(const K (comptime (kf 6)))
(deftrait Speak [Self] (speak [(self (ptr Self)) (n i64)] (-> i64)))
(defstruct P [(a i64) (b i64)])
(def gl (var-static P (P :a 31 :b 32)))
(defn mk2 [(i i64)] (-> P) (mk (+ i 10)))
(defn dynt [(d (dyn Speak)) (n i64)] (-> i64) (speak d n))
(def cat (var-static Cat (Cat :w 4.0 :p (P :a 61 :b 62))))
(impl Speak Dog (speak [(self (ptr Dog)) (n i64)] (-> i64) (+ (* n K) (.age self))))
(impl Dog (mkp [(self (ptr Dog)) (i i64)] (-> P) (mk (+ i (.age self)))) (old [(self (ptr Dog))] (-> i64) (.age self)))
(def dog (var-static Dog (Dog :age 3)))
(def petset (var-static i64 0))
(impl Speak Cat (speak [(self (ptr Cat)) (n i64)] (-> i64) (+ n (.b (primitive/field self p)))))
(defn talk [(T Speak)] [(x (ptr T)) (n i64)] (-> i64) (speak x n))
(defstruct Dog [(age i64)])
(defn mk [(i i64)] (-> P) (P :a (+ i 1) :b (+ i K)))
(defn sum [(p P)] (-> i64) (+ (* 100 (.a p)) (.b p)))
(defstruct Cat [(w f64) (p P)])
(defn upd [(p P)] (-> P) (P :a (.b p) :b (.a p)))
(defn o-mk [] (-> i64) (sum (mk 3)))
(defn o-upd [] (-> i64) (sum (upd (mk 3))))
(defn o-gl [] (-> i64) (+ (* 100 (.a (.cell gl))) (.b (.cell gl))))
(defn o-dog [] (-> i64) (speak (.cell dog) 2))
(defn o-cat [] (-> i64) (speak (.cell cat) 2))
(defn o-talk [] (-> i64) (+ (* 100000 (talk (.cell dog) 3)) (talk (.cell cat) 3)))
(defn o-dynd [] (-> i64) (dynt (.cell dog) 4))
(defn o-dync [] (-> i64) (dynt (.cell cat) 4))
(defn o-pet [] (-> i64) (do (when (= (get petset) 0) (primitive/store! (.cell pet) (.cell dog)) (set petset 1) 0) (speak (primitive/load (.cell pet)) 5)))
(def seen (var-static i64 0))
(defn tick [] (-> i64) (set seen (+ (o-mk) (o-pet) (o-talk))) 0)
(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop (live/steady (tick)) (match (time/Duration::millis 5) (Ok [d] (time/sleep d)) (Err [_] 0)))
  0)
"""

# each what it is, and what the save makes of it
CHANGES = [
    ('(const K (comptime (kf 6)))',
     '(const K (comptime (kf 5)))'),
    ('(speak [(self (ptr Self)) (n i64)] (-> i64)))\n',
     '(speak [(self (ptr Self)) (n i64)] (-> i64)) (loud [(self (ptr Self))] (-> i64)))\n'),
    ('(defstruct P [(a i64) (b i64)])',
     '(defstruct P [(a i64) (b i64) (c i64 :default 5)])'),
    ('(+ (* n K) (.age self))))',
     '(+ (* n K) (.age self))) (loud [(self (ptr Dog))] (-> i64) (* 2 (.age self))))'),
    ('(+ n (.b (primitive/field self p)))))',
     '(+ n (.b (primitive/field self p)))) (loud [(self (ptr Cat))] (-> i64) (primitive/cast i64 (.w self))))'),
]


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

            c.request(op="sync", seconds=60)
            check("as it is built", value("(+ 0 K)") == "12", value("(+ 0 K)"))
            for turn in range(4):
                text, want = APP, "12"
                if turn % 2 == 0:
                    want = "10"
                    for was, now in CHANGES:
                        assert text.count(was) == 1, was
                        text = text.replace(was, now)
                app.write_text(text)
                said = c.request(op="sync", seconds=60).get("value", "")
                check(f"the constant has the value the file says ({turn})", "not-computed" not in said and value("(+ 0 K)") == want,
                      (said, value("(+ 0 K)")))
                check(f"and what reads it has it too ({turn})", value("(o-dog)") == str(2 * int(want) + 3), value("(o-dog)"))
                said = c.request(op="sync", seconds=60).get("value", "")
                check(f"nothing is left for the next save ({turn})", said == "()", said)
            check("the program goes on", value("(+ 1 2)") == "3" and program.poll() is None, program.poll())
        finally:
            program.kill()
            program.wait()
    print(f"follow deferred: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
