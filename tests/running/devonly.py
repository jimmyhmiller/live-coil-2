#!/usr/bin/env python3
"""A program can be live in its development builds only.

    tests/running/devonly.py               (compiler from $COIL, else `coil`)

The program is written with `live.api`: it says where its thread runs the
program (`steady`) and where it blocks (`blocking`), and nothing about live or
serving. Its `Coil.toml` has a profile that makes it live:

    [profile.live]
    inherits = "debug"
    use = ["live", "live.nrepl"]

- Built plainly (`coil build`), it is the program as written: it runs, it
  serves nothing (no `.nrepl-port`), and it has no compiler in it.
- Built with that profile and its state, it serves nREPL from the start of
  `main` by itself, and an edit sent to it lands while it runs.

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
name = "devonly"
entry = "src/app.coil"

[dependencies]
live = {{ path = "{ROOT}" }}

[profile.live]
inherits = "debug"
use = ["live", "live.nrepl"]
"""

APP = """(module app)
(import "live.api" :as live)
(import "coil.io" :use *)
(import "coil.time" :as time)

(defn step [] (-> i64) 1)

(defn* main [] (-> i64)
  (loop
    (live/steady (println "step {}" (step)))
    (live/blocking
      (match (time/Duration::millis 20)
        (Ok [d] (time/sleep d))
        (Err [_] 0))))
  0)
"""


def run_for(program: Path, cwd: Path, seconds: float) -> subprocess.Popen:
    return subprocess.Popen([str(program)], cwd=cwd,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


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
        (work / "src" / "app.coil").write_text(APP)

        # ---- the program as written -------------------------------------------
        plain = subprocess.run([COIL, "build", "-o", "plain"], cwd=work,
                               capture_output=True, text=True)
        check("the program builds plainly", plain.returncode == 0, plain.stdout + plain.stderr)
        if plain.returncode == 0:
            program = run_for(work / "plain", work, 1.0)
            time.sleep(1.0)
            program.kill()
            out, err = program.communicate()
            check("built plainly, it runs", b"step 1" in out, out[-200:])
            check("built plainly, it serves nothing",
                  not (work / ".nrepl-port").exists() and b"nREPL" not in err, err[-300:])
            symbols = subprocess.run(["nm", str(work / "plain")], capture_output=True, text=True).stdout
            check("built plainly, it has no compiler and no server",
                  "jit_api" not in symbols and "live.nrepl" not in symbols and "live.rt.steady" not in symbols,
                  [line for line in symbols.splitlines()
                   if "jit_api" in line or "live.nrepl" in line or "live.rt.steady" in line][:5])

        # ---- the development build ----------------------------------------------
        live = subprocess.run([COIL, "build", "--profile", "live", "-o", "live",
                               "--emit-state", "live.state"], cwd=work,
                              capture_output=True, text=True)
        check("the program builds live with the profile", live.returncode == 0,
              live.stdout + live.stderr)
        if live.returncode == 0:
            program = run_for(work / "live", work, 0)
            try:
                port_file = work / ".nrepl-port"
                for _ in range(200):
                    if port_file.exists() and port_file.read_text().strip():
                        break
                    time.sleep(0.05)
                check("built live, it serves by itself", port_file.exists(), program.poll())
                if port_file.exists():
                    client = nrepl.Client(int(port_file.read_text().strip()))
                    reply = client.eval("(defn step [] (-> i64) 2)", ns="app")
                    check("an edit lands", reply.get("value") == "((redefined step))", reply)
                    reply = client.eval("(step)", ns="app")
                    check("and the program has it", reply.get("value") == "2", reply)
                    client.close()
                    time.sleep(0.3)
            finally:
                program.kill()
                out, err = program.communicate()
            check("the running program took the edit", b"step 2" in out, out[-200:])
            check("it says where it serves", b"live: nREPL on " in err, err[-300:])

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
