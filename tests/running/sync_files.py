#!/usr/bin/env python3
"""A sync follows every file of the program, not only the one it was built
from (research round 43, live-coil-factory-bugs: jit-env sources):

- a program built from main.coil that imports app.util, whose file is
  app/util.coil, has that file among its own: a sync that names no file sends
  what a save of it changed, and the program calls the new definition;
- a save of the entry file is sent the same way;
- a sync with nothing to send says nothing: no file the compiler gave (the
  toolchain's, named `<…>`) is taken for one of the program's.

    tests/running/sync_files.py             (compiler from $COIL, else `coil`)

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

MAIN = """(module main)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "app.util" :as u)

(defn probe [] (-> i64) (+ 10 (u/base)))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

UTIL = """(module app.util)
(import "live")

(defn base [] (-> i64) 1)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[-1500:]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        entry, util = work / "main.coil", work / "app" / "util.coil"
        util.parent.mkdir()
        entry.write_text(MAIN)
        util.write_text(UTIL)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "main.coil", "-o", "main", "--emit-state", "main.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "main")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=120)

            def value(code: str) -> str:
                r = c.eval(code, ns="main")
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            def sync() -> str:
                return c.request(op="sync").get("value", "")

            check("the program answers", value("(probe)") == "11", value("(probe)"))
            said = sync()
            check("a sync before any save says nothing", said == "()", said)

            util.write_text(UTIL.replace("(-> i64) 1)", "(-> i64) 2)"))
            said = sync()
            check("a save of a file the entry imports is sent by a sync that names no file",
                  said == "((redefined base))", said)
            check("and the program calls what the file now says", value("(probe)") == "12", value("(probe)"))

            entry.write_text(MAIN.replace("(+ 10 (u/base))", "(+ 20 (u/base))"))
            said = sync()
            check("a save of the entry file is sent the same way", said == "((redefined probe))", said)
            check("as the program then shows", value("(probe)") == "22", value("(probe)"))

            said = sync()
            check("a sync with nothing to send says nothing", said == "()", said)
        finally:
            program.kill()
            program.wait()

    print(f"sync files: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
