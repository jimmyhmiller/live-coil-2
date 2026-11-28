#!/usr/bin/env python3
"""`coil check --profile live` says what a running program lacks of its files.

    tests/running/gap.py                   (compiler from $COIL, else `coil`)

The program's profile uses `live.check`, and the program runs with its files
followed only when it is asked to sync (`LIVE_WATCH=0`). After each step the
project is checked as an agent checks it, `coil check --profile live`:

- with the program in step with its files, check says nothing of live;
- a struct edit that waits for a migration: the files compile, so check
  passes, and it warns at the struct with live's reason;
- a form that does not compile: Coil's error, as always (a checker runs on
  a program that checks, so that is all check says of it);
- a save the program has not synced: a warning that it has not taken it;
- files held (`hold`): a warning that saves land at `land`;
- a definition sent with eval that no file says: a warning that a restart
  would lose it;
- once the program has stopped, check says nothing of live.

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
name = "gapped"
entry = "src/app.coil"

[dependencies]
live = {{ path = "{ROOT}" }}

[profile.live]
inherits = "debug"
use = ["live", "live.nrepl", "live.check"]
"""

APP = """(module app)
(import "live.api" :as live)
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])

(defstruct Box [(w i64) (h i64)])

(def the-box (var-static Box (Box :w 2 :h 3)))

(defn step [] (-> i64) (.w (.cell the-box)))

(defn* main [] (-> i64)
  (loop
    (live/steady (step))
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
        app = work / "src" / "app.coil"
        app.write_text(APP)
        build = subprocess.run([COIL, "build", "--profile", "live", "-o", "app",
                                "--emit-state", "app.state"], cwd=work,
                               capture_output=True, text=True)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work,
                                   env=dict(os.environ, LIVE_WATCH="0"),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def coil_check() -> subprocess.CompletedProcess:
            return subprocess.run([COIL, "check", "--profile", "live"], cwd=work,
                                  capture_output=True, text=True, timeout=300)

        def lives(done: subprocess.CompletedProcess) -> list[str]:
            return [line for line in (done.stdout + done.stderr).splitlines()
                    if line.startswith("warning: live:")]

        def edit(old: str, new: str) -> None:
            text = app.read_text()
            assert old in text, old
            app.write_text(text.replace(old, new))

        try:
            for _ in range(200):
                if (work / ".nrepl-port").exists() and (work / ".nrepl-port").read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()))

            def sync() -> str:
                return client.request(op="sync").get("value", "")

            sync()
            done = coil_check()
            check("with the program in step with its files, check says nothing of live",
                  done.returncode == 0 and lives(done) == [], done.stdout + done.stderr)

            edit("(defstruct Box [(w i64) (h i64)])", "(defstruct Box [(w i64) (h i64) (area i64)])")
            edit("(Box :w 2 :h 3)", "(Box :w 2 :h 3 :area 6)")
            sync()
            done = coil_check()
            check("a struct edit that waits for a migration: the files compile, so check passes",
                  done.returncode == 0, done.stdout + done.stderr)
            check("and it warns at the struct with live's reason",
                  any("does not have this" in w and "(live/init Box area VALUE)" in w for w in lives(done))
                  and "app.coil:7:" in done.stdout + done.stderr, lives(done))
            edit("(defstruct Box [(w i64) (h i64) (area i64)])",
                 "(defstruct Box [(w i64) (h i64) (area i64 :default 0)])")
            sync()

            edit("(defn step [] (-> i64) (.w (.cell the-box)))",
                 "(defn step [] (-> i64) (* true (.w (.cell the-box))))")
            sync()
            done = coil_check()
            check("a form that does not compile: Coil's error, as always",
                  done.returncode != 0 and "error: in 'app.step'" in done.stdout + done.stderr,
                  done.stdout + done.stderr)
            edit("(defn step [] (-> i64) (* true (.w (.cell the-box))))",
                 "(defn step [] (-> i64) (.w (.cell the-box)))")
            sync()

            edit("(defn step [] (-> i64) (.w (.cell the-box)))",
                 "(defn step [] (-> i64) (.h (.cell the-box)))")
            done = coil_check()
            check("a save the program has not synced: a warning that it has not taken it",
                  any("has not taken this save" in w for w in lives(done)), lives(done))
            sync()
            done = coil_check()
            check("and none once it has", lives(done) == [], lives(done))

            client.request(op="hold")
            done = coil_check()
            check("files held: check says so",
                  any("files are held" in w for w in lives(done)), lives(done))
            client.request(op="land")

            client.eval("(defn extra [] (-> i64) 5)", ns="app")
            done = coil_check()
            check("a definition sent with eval that no file says: a restart would lose it",
                  any("`extra`" in w and "restart would lose it" in w for w in lives(done)), lives(done))
            client.close()
        finally:
            program.kill()
            program.wait()

        done = coil_check()
        check("once the program has stopped, check says nothing of live", lives(done) == [], lives(done))

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
