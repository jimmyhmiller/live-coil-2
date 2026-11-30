#!/usr/bin/env python3
"""Code an eval sends that begins with `(module NAME)`, as a file does, is sent to
the module NAME, the rest of it as it would be (research round 30). A module
the program had none of is said to be new, a new constant to be defined, and
code that is only `(module NAME)` is answered `()` (research round 31).

    tests/running/eval_module.py         (compiler from $COIL, else `coil`)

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

(defn f [] (-> i64) 1)

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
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

            check("an expression after (module app)", value("(module app) (+ (f) 2)") == "3",
                  value("(module app) (+ (f) 2)"))
            said = value("(module app)\n(defn g [] (-> i64) (+ (f) 10))")
            check("a definition after (module app) is an edit of app", "(defined g)" in said, said)
            check("which runs", value("(g)") == "11", value("(g)"))
            said = value("(module app.util) (defn h [] (-> i64) 7)")
            check("a definition after (module app.util) defines it there", "(defined h)" in said, said)
            check("which is a module the program had none of, and the reply says so",
                  "(new-module app.util)" in said, said)
            said = value("(module app) (defn k [] (-> i64) 1)")
            check("one it has is not said to be new", "new-module" not in said, said)
            check("code that is only (module app) is answered ()", value("(module app)") == "()",
                  value("(module app)"))
            said = value("(module app) (const Q 5)")
            check("a new constant is said to be defined", "(defined Q)" in said, said)
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"eval module: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
