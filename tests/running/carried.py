#!/usr/bin/env python3
"""A `defn*` that holds a value of a live type in a local bound outside a
region and reads it inside one is warned of as the program is built: an edit
lands between regions and lays the value out anew where the program holds it,
not in the local (project.md, "Threads"; the research's recommendation 5).

    tests/running/carried.py               (compiler from $COIL, else `coil`)

Two programs are built with their state, as a live program is:

- one whose thread loop reads a `Point` into a local before its loop, and
  uses it in each region: warned of, at the use, naming the local;
- the same loop reading the `Point` inside the region: not warned of.

Both build: a warning is not an error. The first is warned of by `coil check`
too, with no state and no session, so an editor says so before the program
runs.

Exit 0 when both hold.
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
(import "coil.io" :use *)
(import "coil.primitive" :as primitive)
(import "coil.var" :use [Var var-static])

(defstruct Point [(x i64) (y i64)])
(def kept (var-static Point (Point :x 3 :y 4)))
(def total (var-static i64 0))
(defn add [(n i64)] (-> i64) (primitive/store! (.cell total) (+ (primitive/load (.cell total)) n)) 0)
"""

CARRIED = HEAD + """
(defn* main [] (-> i64)
  (let [p (primitive/load (.cell kept))]
    (for [i (range 0 3)]
      (live/steady (add (.x p)))))
  (println "{}" (primitive/load (.cell total)))
  0)
"""

INSIDE = HEAD + """
(defn* main [] (-> i64)
  (for [i (range 0 3)]
    (live/steady
      (let [p (primitive/load (.cell kept))]
        (add (.x p)))))
  (println "{}" (primitive/load (.cell total)))
  0)
"""


def build(source: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(source)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        return subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                              cwd=work, env=env, capture_output=True, text=True, timeout=900)


def checked(source: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(source)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        return subprocess.run([COIL, "check", "app.coil"], cwd=work, env=env,
                              capture_output=True, text=True, timeout=900)


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     {seen[-1500:]}")
            failures.append(what)

    carried = build(CARRIED)
    said = carried.stdout + carried.stderr
    check("a program that carries a live value into a region builds", carried.returncode == 0, said)
    check("and is warned of, naming the local", "live: `p` holds a app.Point from outside this region" in said, said)
    inside = build(INSIDE)
    said = inside.stdout + inside.stderr
    check("one that reads it inside the region builds", inside.returncode == 0, said)
    check("and is not warned of", "from outside this region" not in said, said)
    looked = checked(CARRIED)
    said = looked.stdout + looked.stderr
    check("`coil check` says it too", looked.returncode == 0
          and "live: `p` holds a app.Point from outside this region" in said, said)
    print(f"carried: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
