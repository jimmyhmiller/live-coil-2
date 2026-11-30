#!/usr/bin/env python3
"""A closure that no global holds, only a thread's local, is built again by an
edit that lays its environment out anew, as one a global holds is: `NAME-new`
says each object it makes, and the edit goes through each (Jimmy, 2026-11-29;
the research's twenty-first round). Keeping the pointer between regions is
not warned of: the object stays where it is.

    tests/running/closures_local.py         (compiler from $COIL, else `coil`)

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
(import "coil.closure" :use [defclosure])

(defstruct Point [(x i64) (y i64)])
(defclosure shift [(p Point)] [(d i64)] i64 (+ (.x p) (* 10 (.y p)) d))

(def last (Var :cell (primitive/alloc-static i64)))
(defn record [(v i64)] (-> i64) (primitive/store! (.cell last) v) 0)
(defn seen [] (-> i64) (primitive/load (.cell last)))
(defn make-shift [] (-> (ptr shift)) (shift-new (Point :x 3 :y 4)))

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (let [c (live/steady (make-shift))]
    (loop
      (live/steady (record (shift-call c 100)))
      (match (time/Duration::millis 5)
        (Ok [d] (time/sleep d))
        (Err [_] 0))))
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
        check("a pointer to a closure kept between regions is not warned of",
              "holds a (ptr app.shift) from outside this region" not in said, said)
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

            time.sleep(0.2)
            check("the thread's closure runs", value("(seen)") == "143", value("(seen)"))
            for flip in range(6):
                front = "(z i64 :default 9) " if flip % 2 == 0 else ""
                said = value(f"(defstruct Point [{front}(x i64) (y i64)])")
                check(f"an edit lays Point out anew ({flip})", "(changed Point)" in said, said)
                time.sleep(0.2)
                check(f"and the closure only the thread holds reads the Point it captured ({flip})",
                      value("(seen)") == "143", value("(seen)"))
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"closures local: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
