#!/usr/bin/env python3
"""A live build follows its files (pad live-coil-2-dev-workflow).

    tests/running/watch.py                 (compiler from $COIL, else `coil`)

The program is written with `live.api` and built with the live profile, so it
serves nREPL and follows its files by itself. Nothing here sends it an edit:
the files are only saved, as an editor saves them.

- A save made between the build and the start is in the program once it runs.
- A save while it runs lands, and the program says so on standard error.
- A save that does not compile changes nothing, and once it is fixed it lands.
- A form that uses what another file does not define yet waits, and lands
  once that file is saved.
- A sync of one file the watcher already took (an agent's hook, after the
  save) says what the watcher took of it, once.
- A file that joins the program (a save imports its module) is followed too.
- A program started before its state file is there, or with one that is not its
  own, follows its files once it has it (research round 55).
- A save made while a sync compiles lands, the watcher's first sync too, and so
  does one that puts back what the file said before (research round 56).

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

MANIFEST = f"""[package]
name = "watched"
entry = "src/app.coil"

[dependencies]
live = {{ path = "{ROOT}" }}

[profile.live]
inherits = "debug"
use = ["live", "live.nrepl"]
"""

HELP = """(module help)

(defn base [] (-> i64) 1)
"""

APP = """(module app)
(import "live.api" :as live)
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "help" :use [base])

(defn step [] (-> i64) (base))

(defn* main [] (-> i64)
  (loop
    (live/steady (println "step {}" (step)))
    (live/blocking
      (match (time/Duration::millis 20)
        (Ok [d] (time/sleep d))
        (Err [_] 0))))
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
        (work / "src").mkdir()
        (work / "Coil.toml").write_text(MANIFEST)
        app, helper = work / "src" / "app.coil", work / "src" / "help.coil"
        app.write_text(APP)
        helper.write_text(HELP)
        build = subprocess.run([COIL, "build", "--profile", "live", "-o", "app",
                                "--emit-state", "app.state"], cwd=work,
                               capture_output=True, text=True)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1

        # saved after the build, before the program starts
        helper.write_text(HELP.replace("(defn base [] (-> i64) 1)", "(defn base [] (-> i64) 2)"))

        err_path = work / "err.log"
        with open(err_path, "wb") as err:
            program = subprocess.Popen([str(work / "app")], cwd=work,
                                       stdout=subprocess.DEVNULL, stderr=err)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(200):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port_file.read_text().strip()))

            def value(expr: str) -> str:
                return client.eval(expr, ns="app").get("value", "")

            def until(expr: str, wanted: str, seconds: float = 20.0) -> str:
                deadline = time.time() + seconds
                got = value(expr)
                while got != wanted and time.time() < deadline:
                    time.sleep(0.1)
                    got = value(expr)
                return got

            got = until("(step)", "2")
            check("a save made before the program started is in it once it runs", got == "2", got)

            app.write_text(APP.replace("(defn step [] (-> i64) (base))",
                                       "(defn step [] (-> i64) (* 10 (base)))"))
            got = until("(step)", "20")
            check("a save while it runs lands", got == "20", got)
            check("and the program says so",
                  "live: sync ((redefined step))" in err_path.read_text(), err_path.read_text()[-400:])

            app.write_text(APP.replace("(defn step [] (-> i64) (base))",
                                       "(defn step [] (-> i64)\n  (* true (base)))"))
            time.sleep(1.5)
            check("a save that does not compile changes nothing", value("(step)") == "20", value("(step)"))
            log = err_path.read_text()
            check("and the program says where it is, with Coil's diagnostic",
                  "(pending " in log and "app.coil:8:3" in log, log[-600:])
            app.write_text(APP.replace("(defn step [] (-> i64) (base))",
                                       "(defn step [] (-> i64) (* 100 (base)))"))
            got = until("(step)", "200")
            check("once it is fixed it lands", got == "200", got)

            app.write_text(APP.replace('(import "help" :use [base])', '(import "help" :use [base more])')
                              .replace("(defn step [] (-> i64) (base))",
                                       "(defn step [] (-> i64) (+ (more) (base)))"))
            time.sleep(1.5)
            check("a form that uses what another file does not define yet waits",
                  value("(step)") == "200", value("(step)"))
            helper.write_text(HELP.replace("(defn base [] (-> i64) 1)",
                                           "(defn base [] (-> i64) 2)\n\n(defn more [] (-> i64) 1000)"))
            got = until("(step)", "1002")
            check("and lands once that file is saved", got == "1002", got)

            # an agent's hook asks about the file it saved after the watcher took it
            app.write_text(APP.replace('(import "help" :use [base])', '(import "help" :use [base more])')
                              .replace("(defn step [] (-> i64) (base))",
                                       "(defn step [] (-> i64) (+ 1 (+ (more) (base))))"))
            got = until("(step)", "1003")
            first = client.request(op="sync", file=str(app)).get("value", "")
            check("a sync of a file the watcher already took says what it took",
                  first.startswith("((taken-earlier ") and "redefined step" in first, first)
            again = client.request(op="sync", file=str(app)).get("value", "")
            check("once", again == "()", again)

            # a save that imports a module with a file of its own brings the file in
            extra = work / "src" / "extra.coil"
            extra.write_text("(module extra)\n\n(defn bonus [] (-> i64) 5)\n")
            app.write_text(APP.replace('(import "help" :use [base])',
                                       '(import "help" :use [base more])\n(import "extra" :use [bonus])')
                              .replace("(defn step [] (-> i64) (base))",
                                       "(defn step [] (-> i64) (+ (bonus) (+ (more) (base))))"))
            got = until("(step)", "1007")
            check("a save that imports a new module's file brings it in", got == "1007", got)
            extra.write_text("(module extra)\n\n(defn bonus [] (-> i64) 50)\n")
            got = until("(step)", "1052")
            check("and the program follows that file from then on", got == "1052", got)
            client.close()
        finally:
            program.kill()
            program.wait()

        state = work / "app.state"
        whole = state.read_bytes()

        def said(log: Path, wanted: str, seconds: float = 20.0) -> bool:
            deadline = time.time() + seconds
            while wanted not in log.read_text() and time.time() < deadline:
                time.sleep(0.1)
            return wanted in log.read_text()

        def saved_step(n: int) -> None:
            app.write_text(APP.replace("(defn step [] (-> i64) (base))", f"(defn step [] (-> i64) {n})"))

        # no client is ever connected to this one
        app.write_text(APP)
        helper.write_text(HELP)
        state.unlink()
        log = work / "late.log"
        with open(log, "wb") as err:
            program = subprocess.Popen([str(work / "app")], cwd=work, stdout=subprocess.DEVNULL, stderr=err)
        try:
            check("a program with no state says its files are not followed, and runs",
                  said(log, "files are not followed") and program.poll() is None, log.read_text())
            state.write_bytes(whole[:len(whole) // 3])
            time.sleep(1)
            state.write_bytes(whole)
            check("its state put there, in two parts, it says they are",
                  said(log, "the program's files are followed"), log.read_text())
            saved_step(7)
            check("and a save lands", said(log, "live: sync ((redefined step))"), log.read_text())
            check("and it said once that they were not", log.read_text().count("not followed") == 1, log.read_text())
        finally:
            program.kill()
            program.wait()

        # a file of the same size, so only a request finds that it is right now
        app.write_text(APP)
        state.write_bytes(b"x" * len(whole))
        port_file.unlink()
        log = work / "same.log"
        with open(log, "wb") as err:
            program = subprocess.Popen([str(work / "app")], cwd=work, stdout=subprocess.DEVNULL, stderr=err)
        try:
            check("a program given what is not its state says its files are not followed",
                  said(log, "files are not followed"), log.read_text())
            state.write_bytes(whole)
            for _ in range(200):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port_file.read_text().strip()))
            got = client.eval("(step)", ns="app")
            check("its own put there, a request is answered", got.get("value") == "1", got)
            check("and its files are followed from then on", said(log, "the program's files are followed"),
                  log.read_text())
            saved_step(8)
            check("and a save lands then too", said(log, "live: sync ((redefined step))"), log.read_text())
            client.close()
        finally:
            program.kill()
            program.wait()

        # a constant that takes a second or so to compute keeps a sync compiling
        slow = ("\n(defn sum [(n i64)] (-> i64)\n  (let [(mut t) 0]\n"
                "    (for [i (range 0 n)] (set! t (primitive/iadd (load t) (primitive/irem i 7))))\n    (load t)))\n")

        def slowly(step: int, n: int) -> str:
            return (APP.replace('(import "help" :use [base])',
                                '(import "help" :use [base])\n(import "coil.primitive" :as primitive)')
                       .replace("(defn step [] (-> i64) (base))",
                                f"{slow}(const S (comptime (sum {n})))\n(defn step [] (-> i64) (+ {step} (* 0 S)))"))

        def started(name: str) -> tuple[subprocess.Popen, nrepl.Client, Path]:
            port_file.unlink()
            log = work / name
            with open(log, "wb") as err:
                program = subprocess.Popen([str(work / "app")], cwd=work, stdout=subprocess.DEVNULL, stderr=err)
            for _ in range(200):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            return program, nrepl.Client(int(port_file.read_text().strip()), timeout=120), log

        def ends_at(client: nrepl.Client, expr: str, wanted: str, seconds: float = 30.0) -> str:
            deadline = time.time() + seconds
            got = ""
            while got != wanted and time.time() < deadline:
                time.sleep(0.2)
                got = client.eval(expr, ns="app").get("value", "")
            return got

        # the file is not as it was built, and is saved again as the first sync
        # compiles it
        for wait in (0.3, 0.6, 0.9):
            app.write_text(slowly(1, 300_000_000))
            program, client, log = started("first.log")
            try:
                time.sleep(wait)
                app.write_text(slowly(2, 300_000_000))
                got = ends_at(client, "(step)", "2")
                check(f"a save {wait} s after the start, as the first sync compiles, lands", got == "2",
                      (got, log.read_text()[-600:]))
                client.close()
            finally:
                program.kill()
                program.wait()

        # a client's edit waits for an expression that runs, and the watcher's
        # sync of app.coil for that edit: help.coil is saved before the sync
        # reads it, and put back as the sync compiles
        app.write_text(APP)
        helper.write_text(HELP)
        program, client, log = started("back.log")
        try:
            got = ends_at(client, "(step)", "1")
            check("the program starts as its files say", got == "1", got)
            time.sleep(1)
            client.send(op="eval", ns="app",
                        code="(match (time/Duration::millis 4000) (Ok [d] (do (time/sleep d) 1)) (Err [_] 0))")
            time.sleep(0.5)
            edit = client.send(op="eval", ns="app", code="(defn other [] (-> i64) 1)")
            time.sleep(0.5)
            app.write_text(slowly(0, 900_000_000).replace("(+ 0 (* 0 S))", "(+ (* 0 S) (* 10 (base)))"))
            time.sleep(1.5)
            helper.write_text(HELP.replace("(defn base [] (-> i64) 1)", "(defn base [] (-> i64) 2)"))
            while True:
                m = client.receive()
                if m.get("id") == edit and ("value" in m or "ex" in m):
                    break
            time.sleep(0.5)
            helper.write_text(HELP)
            deadline = time.time() + 60
            while "(defined S)" not in log.read_text() and time.time() < deadline:
                time.sleep(0.1)
            got = ends_at(client, "(step)", "10")
            check("a file saved before a sync read it, and put back as it compiled, is sent as it is",
                  got == "10", (got, log.read_text()[-600:]))
            client.close()
        finally:
            program.kill()
            program.wait()

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
