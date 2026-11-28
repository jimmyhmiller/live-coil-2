#!/usr/bin/env python3
"""A change that spans several saves lands as one edit (`hold`, `land`).

    tests/running/hold.py                  (compiler from $COIL, else `coil`)

A live program with two files runs, following its files by itself. Its files
are held, and a change is made in several saves: a function's signature in
one file, then its caller in the other.

- While the files are held, a sync checks each save against the program and
  lands none of it: what would land is said, and the program runs what it ran.
- A form that does not check is said, with Coil's diagnostic at its line, as
  a sync says it; the rest still checks.
- The program's own watcher sends nothing while the files are held.
- A held change lands whole or not at all: a save that would pause a
  function it does not touch (a signature without its callers) is said as
  not landing yet, with the function and the checker's reason, and a `land`
  then lands none of it and the files stay held.
- `land` lets the files go and sends all of it as one edit: nothing pauses,
  though the signature alone would pause its caller.
- After that the program follows its files as before.
- A held save that imports a module with a new file is checked with it, and
  the file lands with the rest.
- A held save of one file (an agent's hook names only that file) is checked
  with what every held file says, as they will land together.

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

LIB = """(module lib)
(import "live")

(defn scale [(x i64)] (-> i64) (* x 2))
"""

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "lib" :use [scale])

(defn a [] (-> i64) 1)

(defn b [] (-> i64) (scale 3))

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
        app, lib = work / "app.coil", work / "lib.coil"
        app.write_text(APP)
        lib.write_text(LIB)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        # the program follows its files by itself (`start-nrepl!` does when asked)
        program = subprocess.Popen([str(work / "app")], cwd=work, env=dict(os.environ, LIVE_WATCH="1"),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                if (work / ".nrepl-port").exists() and (work / ".nrepl-port").read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()))

            def sync() -> str:
                return client.request(op="sync").get("value", "")

            def value(expr: str) -> str:
                return client.eval(expr, ns="app").get("value", "")

            def edit(path: Path, old: str, new: str) -> None:
                text = path.read_text()
                assert old in text, old
                path.write_text(text.replace(old, new))

            check("hold and land are among the server's operations",
                  {"hold", "land"} <= set(client.request(op="describe").get("ops", {})), None)
            reply = client.request(op="hold").get("value", "")
            check("the files are held", reply == "((holding))", reply)

            edit(lib, "(defn scale [(x i64)] (-> i64) (* x 2))",
                 "(defn scale [(x i64) (by i64)] (-> i64) (* x by))")
            time.sleep(1.0)
            report = sync()
            check("a held save that would pause a function it does not touch is said as not landing yet",
                  report.startswith("((holding) ") and "b would have to pause" in report
                  and "expects 2 args, got 1" in report and '"scale"' in report
                  and "paused" not in report and "retyped" not in report, report)
            check("the program runs what it ran, and its watcher sent nothing",
                  value("(b)") == "6", value("(b)"))
            report = client.request(op="land").get("value", "")
            check("land then lands none of it, and the files stay held",
                  report.endswith("(holding))") and "b would have to pause" in report
                  and "retyped" not in report and "paused" not in report, report)
            check("and the program still runs what it ran", value("(b)") == "6", value("(b)"))
            report = sync()
            check("and the files are held still", report.startswith("((holding) "), report)

            edit(app, "(defn a [] (-> i64) 1)", "(defn a [] (-> i64)\n  (+ 1 true))")
            report = sync()
            line = app.read_text().splitlines().index("  (+ 1 true))") + 1
            check("a held form that does not check is said, with Coil's diagnostic at its line",
                  '"a" "error: in ' in report and f"app.coil:{line}:" in report and '"scale"' in report,
                  report)
            check("and the program still runs the a it had", value("(a)") == "1", value("(a)"))

            edit(app, "(defn a [] (-> i64)\n  (+ 1 true))", "(defn a [] (-> i64) 10)")
            edit(app, "(defn b [] (-> i64) (scale 3))", "(defn b [] (-> i64) (scale 3 5))")
            report = sync()
            check("once it checks, all of it is held",
                  report.count("(held ") == 3 and "pending" not in report, report)
            check("and still not landed", value("(b)") == "6" and value("(a)") == "1",
                  (value("(a)"), value("(b)")))

            report = client.request(op="land").get("value", "")
            check("land sends it all as one edit, and nothing pauses",
                  "(retyped scale)" in report and "(redefined a)" in report and "(redefined b)" in report
                  and "paused" not in report and "holding" not in report and "pending" not in report,
                  report)
            check("and the program runs it", value("(b)") == "15" and value("(a)") == "10",
                  (value("(a)"), value("(b)")))
            check("the files are no longer held", sync() == "()", sync())

            edit(app, "(defn a [] (-> i64) 10)", "(defn a [] (-> i64) 11)")
            deadline = time.time() + 20
            while value("(a)") != "11" and time.time() < deadline:
                time.sleep(0.1)
            check("and the program follows its files as before", value("(a)") == "11", value("(a)"))

            client.request(op="hold")
            (work / "extra.coil").write_text("(module extra)\n(import \"live\")\n\n(defn bonus [] (-> i64) 5)\n")
            edit(app, '(import "lib" :use [scale])', '(import "lib" :use [scale])\n(import "extra" :use [bonus])')
            edit(app, "(defn a [] (-> i64) 11)", "(defn a [] (-> i64) (+ 11 (bonus)))")
            report = sync()
            check("a held save that imports a new module's file is checked with it",
                  '"bonus")' in report and '"a")' in report and "pending" not in report, report)
            check("and the program does not have it yet", value("(a)") == "11", value("(a)"))
            report = client.request(op="land").get("value", "")
            check("land brings the file in with the rest",
                  "(defined bonus)" in report and "(redefined a)" in report, report)
            check("and the program runs it", value("(a)") == "16", value("(a)"))

            client.request(op="hold")
            edit(lib, "(defn scale [(x i64) (by i64)] (-> i64) (* x by))",
                 "(defn scale [(x i64) (by i64)] (-> i64) (* x by))\n\n(defn triple [(x i64)] (-> i64) (* 3 x))")
            client.request(op="sync", file=str(lib))
            edit(app, "(defn a [] (-> i64) (+ 11 (bonus)))", "(defn a [] (-> i64) (lib/triple (bonus)))")
            report = client.request(op="sync", file=str(app)).get("value", "")
            check("a held save of one file is checked with what the other held files say",
                  '"a")' in report and '"triple")' in report and "pending" not in report, report)
            report = client.request(op="land").get("value", "")
            check("and lands with them", "(defined triple)" in report and value("(a)") == "15",
                  (report, value("(a)")))
            client.close()
        finally:
            program.kill()
            program.wait()

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
