#!/usr/bin/env python3
"""A live release recurses as deep as Coil's own: functions that call each other in tail
position, taking the same things or different ones, run to any depth (round 74). live goes
by the compiler's tail calls to find what a thread holds, and asks nothing of LLVM for it
that costs this (`primitive/exact-tail-calls!`).

    tests/running/deep_release.py         (compiler from $COIL, else `coil`)

Exit 0 when each holds.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COIL = os.environ.get("COIL") or shutil.which("coil")

APP = """(module deep)
(import "coil.io" :use *)
(defstruct Big [(a i64) (b i64) (c i64) (d i64)])
(defn same-a [(n i64) (s i64)] (-> i64) (if (= n 0) s (same-b (- n 1) (+ s 1))))
(defn same-b [(n i64) (s i64)] (-> i64) (if (= n 0) s (same-a (- n 1) (+ s 2))))
(defn more-a [(n i64)] (-> i64) (if (= n 0) 7 (more-b (- n 1) 1 2)))
(defn more-b [(n i64) (x i64) (y i64)] (-> i64) (if (= n 0) (+ x y) (more-a (- n 1))))
(defn big-a [(n i64) (v Big)] (-> i64) (if (= n 0) (.a v) (big-b v (- n 1))))
(defn big-b [(v Big) (n i64)] (-> i64) (if (= n 0) (.b v) (big-a (- n 1) v)))
(defn* main [(argc i32) (argv (ptr (ptr i8)))] (-> i64)
  (let [n 20000000]
    (println "{}" (cond (= argc 2) (same-a n 0)
                        (= argc 3) (more-a n)
                        :else (big-a n (Big :a 5 :b 6 :c 7 :d 8))))
    0))
"""


def main() -> int:
    failures = 0
    with tempfile.TemporaryDirectory(prefix="live-deep-") as tmp:
        work = Path(tmp).resolve()
        (work / "deep.coil").write_text(APP)
        env = dict(os.environ, LIVE_WATCH="0", COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        for how in (["--release"], []):
            built = subprocess.run([COIL, "build", *how, "deep.coil", "--use", "live", "-o", "deep", "--emit-state", "deep.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            if built.returncode:
                print("FAIL it builds", (built.stdout + built.stderr)[-1500:])
                failures += 1
                continue
            for what, n, gives in (("that take the same", 1, "30000000"), ("that take different things", 2, "7"),
                                   ("that take a struct by value", 3, "5")):
                ran = subprocess.run([str(work / "deep"), *["x"] * n], capture_output=True, text=True, timeout=120)
                ok = ran.returncode == 0 and ran.stdout.strip() == gives
                print(f"{'ok  ' if ok else 'FAIL'} {'release' if how else 'debug'}: functions {what} call each other 20,000,000 times")
                if not ok:
                    print(f"     exit {ran.returncode}, got {ran.stdout.strip()!r}, not {gives!r}")
                    failures += 1
    print(f"deep release: {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
