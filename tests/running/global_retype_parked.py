#!/usr/bin/env python3
"""An edit that gives a global another type, while an expression waits on a
paused function that reads it (research round 33):

- the global holds what its new definition says, in a cell of its own, and
  the one it had stays as it was: the edit lays nothing out anew, and lands
  without waiting for the parked expression;
- a fix of the paused function, written for the program as the edit leaves
  it, lands, and the expression goes on into it.

    tests/running/global_retype_parked.py         (compiler from $COIL, else `coil`)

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
(import "coil.primitive" :as primitive)
(import "coil.var" :use [Var var-static])

(def g (var-static i64 5))
(def ticks (Var :cell (primitive/alloc-static i64)))
(defn g-app [] (-> i64) (primitive/load (.cell g)))
(defn tick [] (-> i64) (primitive/store! (.cell ticks) (+ (primitive/load (.cell ticks)) 1)) 0)
(defn ticks-now [] (-> i64) (primitive/load (.cell ticks)))

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (live/steady (tick))
    (match (time/Duration::millis 5)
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
        if built.returncode != 0:
            print(f"FAIL the program builds\n{built.stdout}{built.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                port = work / ".nrepl-port"
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            port = int((work / ".nrepl-port").read_text().strip())
            client = nrepl.Client(port, timeout=60)

            def ev(c, code: str) -> dict:
                return c.eval(code, ns="app")

            def value(c, code: str) -> str:
                r = ev(c, code)
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            said = value(client, "(def g (var-static f64 9.5))")
            check("g becomes an f64, pausing g-app", "(reset g" in said and "(paused g-app" in said, said)
            # an expression waits on the paused g-app, on its own connection
            other = nrepl.Client(port, timeout=60)
            r = ev(other, "(g-app)")
            check("an expression that calls it is answered `paused`, and parks", r.get("ex") == "paused", str(r))
            began = time.monotonic()
            said = value(client, "(def g (var-static i64 7))")
            check("g becomes an i64 again, and the edit does not wait for the parked expression",
                  "(reset g \"its type changed\")" in said and time.monotonic() - began < 10,
                  f"{said} after {time.monotonic() - began:.1f}s")
            said = value(client, "(defn g-app [] (-> i64) (+ 1 (primitive/load (.cell g))))")
            check("a fix written for the program as it is now lands", "(redefined g-app)" in said, said)
            check("and g-app reads g's new value", value(client, "(g-app)") == "8", value(client, "(g-app)"))
            first = value(client, "(ticks-now)")
            time.sleep(0.3)
            check("the program ticks", value(client, "(ticks-now)") != first, first)
            other.close()
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"global retype parked: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
