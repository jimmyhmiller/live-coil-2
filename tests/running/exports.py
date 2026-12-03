#!/usr/bin/env python3
"""A program whose modules have `(export …)` lists is edited as any other
(research round 61). An edit writes the cells of other modules' functions and
walks their globals, through functions live gives each module; it named them
through an import, which an export list refuses: with one in another module, a
struct could not be laid out anew, nor a function given other types.

- with a list in the module that is edited, in one it uses, in one that uses
  it, and in both: a function given other types and its callers, a struct, one
  another module's global holds, a constant, a private function, a global;
- a save that changes both files.

    tests/running/exports.py         (compiler from $COIL, else `coil`)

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

UTIL_EXPORTS = "(export far Shape shape-n shape)\n"
APP_EXPORTS = "(export uses age)\n"

UTIL = """(module util)
(import "live")
(import "coil.var" :use [Var var-static])
EXPORTS(defstruct Shape [(n i64)])
(def hidden (var-static Shape (Shape :n 4)))
(const SIZE 3)
(defn secret [(n i64)] (-> i64) (+ n SIZE))
(defn far [(n i64)] (-> i64) (secret n))
(defn shape-n [(s (ptr Shape))] (-> i64) (.n s))
(defn shape [] (-> (ptr Shape)) (.cell hidden))
"""

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])
(import "util" :as util)
EXPORTS(defstruct Dog [(age i64)])
(def dog (var-static Dog (Dog :age 3)))
(def mine (var-static util/Shape (util/Shape :n 9)))
(defn age [] (-> i64) (.age (.cell dog)))
(defn uses [] (-> i64) (+ (util/far 1) (util/shape-n (.cell mine)) (util/shape-n (util/shape))))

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

    def run(what: str, util_exports: str, app_exports: str) -> None:
        def check(said: str, ok: bool, seen) -> None:
            print(("ok   " if ok else "FAIL ") + what + ": " + said)
            if not ok:
                print(f"     got {str(seen)[-900:]!r}")
                failures.append(said)

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            app, util = work / "app.coil", work / "util.coil"
            app_text, util_text = APP.replace("EXPORTS", app_exports), UTIL.replace("EXPORTS", util_exports)
            app.write_text(app_text)
            util.write_text(util_text)
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
            build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            if build.returncode != 0:
                check("builds", False, build.stdout + build.stderr)
                return
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=60)

                def value(code: str, ns: str = "app") -> str:
                    r = client.eval(code, ns=ns)
                    return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

                def edit(said: str, ns: str, code: str, wanted: list[str], uses: str | None) -> None:
                    got = value(code, ns)
                    check(said, all(w in got for w in wanted) and not got.startswith("ERR"), got)
                    if uses is not None:
                        got = value("(uses)")
                        check(said + ": and its caller answers", got == uses, got)

                check("the program answers", value("(uses)") == "17", value("(uses)"))
                edit("a private function", "util", "(defn secret [(n i64)] (-> i64) (+ n SIZE 10))", ["(redefined secret)"], "27")
                edit("a constant", "util", "(const SIZE 4)", ["(redefined SIZE)"], "28")
                edit("a function given other types", "util", "(defn far [(n i64) (k i64)] (-> i64) (+ n k))",
                     ["(retyped far)", "(paused uses "], None)
                edit("and put back", "util", "(defn far [(n i64)] (-> i64) (secret n))", ["(retyped far)"], None)
                # by eval what that paused is the client's to send again (SPEC.md A1)
                own = next(line for line in app_text.splitlines() if line.startswith("(defn uses "))
                edit("and its caller sent again", "app", own, ["(redefined uses)"], "28")
                edit("a struct another module's global holds", "util", "(defstruct Shape [(z i64 :default 1) (n i64)])",
                     ["(changed Shape)"], "28")
                edit("a struct, with another module's globals to walk", "app",
                     "(defstruct Dog [(tag i64 :default 5) (age i64)])", ["(changed Dog)"], "28")
                check("and it is read right", value("(age)") == "3", value("(age)"))
                edit("a global", "util", "(def hidden (var-static Shape (Shape :n 40)))", ["(redefined hidden)"], None)
                util.write_text(util_text.replace("[(n i64)])\n(def", "[(n i64) (w i64 :default 2)])\n(def")
                                .replace("(+ n SIZE)", "(+ n SIZE 1)"))
                app.write_text(app_text.replace("[(age i64)]", "[(age i64) (w i64 :default 7)]")
                               .replace("(defn uses [] (-> i64) (+ ", "(defn uses [] (-> i64) (+ 100 "))
                said = client.request(op="sync").get("value", "")
                check("a save of both files lands", "(changed Shape)" in said and "(changed Dog)" in said
                      and "rejected" not in said and "pending" not in said, said)
                # SIZE is what the eval made it, 4: the save does not change it
                check("and answers", value("(uses)") == "119", value("(uses)"))
                client.close()
            except (OSError, EOFError, TimeoutError) as error:
                check("the program goes on", False, (repr(error), program.poll()))
            finally:
                program.kill()
                program.wait()

    run("no list", "", "")
    run("in the module used", UTIL_EXPORTS, "")
    run("in the module that uses it", "", APP_EXPORTS)
    run("in both", UTIL_EXPORTS, APP_EXPORTS)
    print(f"exports: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
