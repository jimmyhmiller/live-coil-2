#!/usr/bin/env python3
"""The functions an expression leaves are retired by the next submission that
lands in its module, and only by one that lands.

    tests/running/retire.py                (compiler from $COIL, else `coil`)

Each expression sent over nREPL is compiled as functions of their own: its
printer's subject (`live--expression-N`) and the expression with its printer
(`live--expression-N+1`). Once it has run, the next submission to its module
carries their `retire-defn`s, so the session does not keep every expression
ever sent (coexist §2: memory bounded, never of edit history). A submission
that does not land retires nothing, so they are still retired by the next one
that does:

- an expression that does not compile;
- an edit that does not compile;
- a sync of held files, which is checked and never lands.

Each check asks for a function the expressions before it left: it is gone
when the session no longer defines it. The names are the server's, in the
order it makes them: two for an expression that compiles, one for an
expression whose subject does not.

Exit 0 when every check holds.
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

(defn a [] (-> i64) 1)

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

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {seen!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        app = work / "app.coil"
        app.write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                if (work / ".nrepl-port").exists() and (work / ".nrepl-port").read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()))

            def ran(expr: str) -> dict:
                reply = client.eval(expr, ns="app")
                # the expression's function joins the list once it has returned
                time.sleep(0.2)
                return reply

            def gone(n: int) -> tuple[bool, dict]:
                """Whether the session no longer defines live--expression-N.
                Asking is an expression of its own, whose subject does not
                compile when the function is gone: it takes one name."""
                reply = client.eval(f"(primitive/fnptr-of live--expression-{n})", ns="app")
                return ("value" not in reply and "live--expression-" in reply.get("err", ""), reply)

            def edit(old: str, new: str) -> None:
                text = app.read_text()
                assert old in text, old
                app.write_text(text.replace(old, new))

            # 1, 2
            check("an expression runs", ran("(+ 3 4)").get("value") == "7", None)
            # 3: does not compile
            ran("(+ 1 true)")
            ok, reply = gone(1)  # 4
            check("an expression that does not compile retires nothing: the next submission does",
                  ok, reply)
            ok, reply = gone(2)  # 5
            check("both of the expression's functions", ok, reply)

            # 6, 7
            ran("(+ 3 4)")
            reply = client.eval("(defn a [] (-> i64)\n  (+ 1 true))", ns="app")
            check("an edit that does not compile is refused", reply.get("ex") == "does-not-compile", reply)
            ok, reply = gone(6)  # 8
            check("and retires nothing: the next submission does", ok, reply)

            # 9, 10
            ran("(+ 3 4)")
            client.request(op="hold")
            edit("(defn a [] (-> i64) 1)", "(defn a [] (-> i64) 2)")
            report = client.request(op="sync").get("value", "")
            check("a sync of held files is checked", "(held " in report, report)
            report = client.request(op="land").get("value", "")
            check("and lands when they are let go", "(redefined a)" in report, report)
            ok, reply = gone(9)  # 11
            check("the held check retired nothing, and what landed did", ok, reply)
            ok, reply = gone(10)  # 12
            check("both of the expression's functions", ok, reply)
            client.close()
        finally:
            program.kill()
            program.wait()

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
