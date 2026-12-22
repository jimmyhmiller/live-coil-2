#!/usr/bin/env python3
"""Externs through `sync` (research round 38c). Coil binds what calls an extern
to the symbol it declared, and refuses another declaration of it, so live
gives a running program none, as of a `defn*`:

- a new extern, and a function that calls it, land, each said once;
- an extern changed is not sent: sync says it waits on a restart, and the
  rest of the save, and every save after, lands;
- an extern the file no longer has stays in the program, and sync says so.

    tests/running/sync_externs.py         (compiler from $COIL, else `coil`)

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
(import "coil.cc" :as cc)
(extern labs :cc (cc/NativeCc::C) [i64] (-> i64))
(defn mag [(x i64)] (-> i64) (labs x))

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
            print(f"     got {str(seen)[-1500:]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        app = work / "app.coil"
        app.write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(200):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port_file.read_text().strip()), timeout=60)

            def sync() -> str:
                reply = client.request(op="sync")
                return reply.get("value", repr(reply))

            def value(expr: str) -> str:
                r = client.eval(expr, ns="app")
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def edit(old: str, new: str) -> None:
                text = app.read_text()
                assert old in text, old
                app.write_text(text.replace(old, new))

            LABS = "(extern labs :cc (cc/NativeCc::C) [i64] (-> i64))"
            MAG = "(defn mag [(x i64)] (-> i64) (labs x))"
            check("the program calls its extern", value("(mag -3)") == "3", value("(mag -3)"))

            edit(MAG, MAG + "\n(extern toupper :cc (cc/NativeCc::C) [i32] (-> i32))\n(defn up [] (-> i64) (cast i64 (toupper 97)))")
            said = sync()
            check("a new extern and its caller land, each said once",
                  said.count("(defined toupper)") == 1 and "(defined up)" in said, said)
            check("and run", value("(up)") == "65", value("(up)"))

            edit(LABS, "(extern labs :cc (cc/NativeCc::C) [i64 i64] (-> i64))")
            said = sync()
            check("an extern changed is not sent: it waits on a restart", said.startswith("((restart ") and '"labs"' in said,
                  said)
            edit(MAG, "(defn mag [(x i64)] (-> i64) (+ 1000 x))")
            said = sync()
            check("and a later save of something else lands", "(redefined mag)" in said and "(restart " in said
                  and "rejected" not in said, said)
            check("holding what the file says", value("(mag 3)") == "1003", value("(mag 3)"))

            edit("(extern labs :cc (cc/NativeCc::C) [i64 i64] (-> i64))\n", "")
            said = sync()
            check("an extern the file no longer has stays, and sync says so",
                  said.startswith("((kept ") and "(extern labs" in said and "pending-delete" not in said, said)
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"sync externs: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
