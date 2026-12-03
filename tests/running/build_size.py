#!/usr/bin/env python3
"""What building a live program with its state costs is in step with the program
(research round 68). Live's transform goes through every form of it, and what it makes
is kept until it returns: a look at the whole module for each of its forms costs the
square of the module, in memory as in time. Such looks had the build of 800 functions
take 4 GB, and of 1,600 more than 12.

A program of 200 functions, and one of 800: what each function more adds to the most
memory the build has at once, which does not depend on what else the machine does, is
held to a budget.

    tests/running/build_size.py         (compiler from $COIL, else `coil`)

Exit 0 when it holds.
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

SMALL, LARGE = 200, 800
# a function more took 364 KB, and 3,286 KB before (2026-12-03, coil 5d4c43b5)
BUDGET_KB = 1200

HEAD = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])
(defstruct P [(a i64) (b i64)])
(def p (var-static P (P :a 1 :b 2)))
"""
MAIN = """
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


def peak_kb(functions: int) -> int:
    """The most memory a build of a program of FUNCTIONS has at once, in KB."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        body = "\n".join(f"(defn f{i} [(x i64)] (-> i64)\n  (let [y (+ x {i})]\n    (if (> y 3) (+ y (.a (.cell p))) (* y 2))))"
                         for i in range(functions))
        (work / "app.coil").write_text(HEAD + body + MAIN)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        with (work / "said").open("w") as said:
            build = subprocess.Popen([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                                     cwd=work, env=env, stdout=said, stderr=said)
            _, status, used = os.wait4(build.pid, 0)
            build.returncode = os.waitstatus_to_exitcode(status)
        if build.returncode != 0:
            raise SystemExit(f"FAIL a program of {functions} functions builds\n{(work / 'said').read_text()[-1500:]}")
        # bytes on macOS, KB elsewhere
        return used.ru_maxrss // 1024 if sys.platform == "darwin" else used.ru_maxrss


def main() -> int:
    small, large = peak_kb(SMALL), peak_kb(LARGE)
    each = (large - small) / (LARGE - SMALL)
    ok = each <= BUDGET_KB
    print(("ok   " if ok else "FAIL ")
          + f"each function more takes {each:.0f} KB to build ({SMALL} functions {small // 1024} MB, {LARGE} {large // 1024} MB; budget {BUDGET_KB} KB)")
    print(f"build size: {0 if ok else 1} failed")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
