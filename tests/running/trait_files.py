#!/usr/bin/env python3
"""A struct that has a trait impl, laid out anew in a program of two files
(research round 57): the impl is declared again with it, and can be edited
after. Coil asked in the other module which type the kept impl names found
another one or none (coil 1850a7ef; the reference is right), so the impl went
with the struct, the method live gives the trait was said to be paused, and
every sync of an edit of the impl was rejected.

    tests/running/trait_files.py         (compiler from $COIL, else `coil`)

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

UTIL = """(module app.util)
(import "live")
(defn far [(n i64)] (-> i64) (+ 80 n))
"""

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.var" :use [Var var-static])
(import "app.util" :as util)

(deftrait Speak [Self] (speak [(self (ptr Self))] (-> i64)))
(defstruct Dog [(age i64)])
(def dog (var-static Dog (Dog :age 3)))
(defn dogp [] (-> (ptr Dog)) (.cell dog))
(impl Speak Dog (speak [(self (ptr Dog))] (-> i64) (+ 600 (.age self))))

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

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[-1000:]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        app = work / "app.coil"
        (work / "app").mkdir()
        (work / "app" / "util.coil").write_text(UTIL)
        app.write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app.bin", "--emit-state", "app.bin.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app.bin")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port = work / ".nrepl-port"
            for _ in range(400):
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port.read_text().strip()), timeout=120)

            def value(code: str) -> str:
                r = client.eval(code, ns="app")
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def sync() -> str:
                return client.request(op="sync").get("value", "")

            text = APP.replace("[(age i64)]", "[(tag i64 :default 5) (age i64)]")
            app.write_text(text)
            said = sync()
            check("the struct is laid out anew, and its impl with it",
                  "(changed Dog)" in said and "(recompiled speak)" in said and "paused" not in said, said)
            check("the impl reads it", value("(speak (dogp))") == "603", value("(speak (dogp))"))
            app.write_text(text.replace("600", "700"))
            said = sync()
            check("the impl is edited after it", said == "((redefined speak))", said)
            check("and runs", value("(speak (dogp))") == "703", value("(speak (dogp))"))
            check("and nothing is left to send", sync() == "()", sync())
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"trait files: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
