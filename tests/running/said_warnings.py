#!/usr/bin/env python3
"""What Coil warns of in code that a running program takes reaches whoever sent it (round 74,
c3bndu5fqy4): an edit's in its reply, as `(warning TEXT)` with the place, a save's in the
sync's, and an expression's before its value. A warning of a function the edit only compiles
again was said when that was written, and isn't said again.

    tests/running/said_warnings.py         (compiler from $COIL, else `coil`)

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
(import "live.api" :as live)
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(defn noisy [(x Code)] (-> Code) (primitive/warn x "mind \\"this\\" one") x)
(defstruct P [(x i64)])
(defn old [(p (ptr P))] (-> i64) (+ (.x p) (noisy 1)))
(defn f [] (-> i64) 1)
(defn g [] (-> i64) 1)
(defn step [] (-> i64) 0)
(defn* main [] (-> i64)
  (loop (live/steady (step)) (match (time/Duration::millis 10) (Ok [d] (time/sleep d)) (Err [_] 0)))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[-1200:]!r}", flush=True)
            failures.append(what)

    with tempfile.TemporaryDirectory(prefix="live-warnings-") as tmp:
        work = Path(tmp).resolve()
        app = work / "app.coil"
        app.write_text(APP)
        env = dict(os.environ, LIVE_WATCH="0", COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_STATE=str(work / "app.state"))
        build = subprocess.run([COIL, "build", "app.coil", "--use", "live", "--use", "live.nrepl", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        check("the program builds", build.returncode == 0, build.stdout + build.stderr)
        if build.returncode:
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port = work / ".nrepl-port"
            for _ in range(400):
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            c = nrepl.Client(int(port.read_text().strip()), timeout=60)
            warned = '(warning "mind \\"this\\" one'

            r = c.eval("(defn f [] (-> i64) (noisy 2))", ns="app", file="typed.coil", line=40)
            said = r.get("value", "")
            check("an edit's warning is in its reply", "(redefined f)" in said and said.count(warned) == 1, r)
            check("with its place", "typed.coil:40:" in said, r)
            r = c.eval("(f)", ns="app")
            check("and the edit landed", r.get("value") == "2" and r["notes"] == "", r)

            r = c.eval("(defn f [] (-> i64) 3)", ns="app")
            check("one that has none says none", r.get("value") == "((redefined f))" and r["notes"] == "", r)
            r = c.eval("(defstruct P [(y i64 :default 0) (x i64)])", ns="app")
            check("nor does one that compiles what had one again",
                  "(recompiled old)" in r.get("value", "") and "(warning" not in r["value"] and r["notes"] == "", r)

            r = c.eval("(+ 1 (noisy 4))", ns="app", file="typed.coil", line=50)
            check("an expression's is told before its value", r.get("value") == "5" and r["notes"].count('mind "this" one') == 1
                  and "typed.coil:50:" in r["notes"], r)

            text = app.read_text()
            app.write_text(text.replace("(defstruct P [(x i64)])", "(defstruct P [(y i64 :default 0) (x i64)])")
                           .replace("(defn g [] (-> i64) 1)", "(defn g [] (-> i64) (noisy 6))")
                           .replace("(defn f [] (-> i64) 1)", "(defn f [] (-> i64) 5)"))
            r = c.request(op="sync")
            said = r.get("value", "")
            check("a save's is in the sync's report, with its line in the file",
                  "(redefined g)" in said and said.count(warned) == 1 and f"app.coil:{1 + text[:text.index('(defn g ')].count(chr(10))}:" in said, r)
            r = c.request(op="sync")
            check("and the next sync says it no more", "(warning" not in r.get("value", ""), r)
            c.close()
        except (OSError, EOFError, TimeoutError) as error:
            check(f"the program answers ({error!r})", False, program.poll())
        finally:
            program.kill()
            program.wait()
    print(f"warnings: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
