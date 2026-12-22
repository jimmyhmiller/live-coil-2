#!/usr/bin/env python3
"""Thread entries an eval defines (research round 38):

- a new `defn*`, as any new definition, is said to be defined;
- one with a calling convention of its own (a thread's entry, a callback)
  that calls a live function outside every region is warned of in the
  edit's reply, as the build warns of it; Coil keeps no warnings of a
  submission it accepts, so live says it as a record, `(warning TEXT)`.

    tests/running/eval_entries.py         (compiler from $COIL, else `coil`)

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
(import "coil.primitive" :as primitive)
(import "coil.var" :use [Var var-static])
(def n (var-static i64 0))
(defn bump [] (-> i64) (primitive/store! (.cell n) (+ 1 (primitive/load (.cell n)))) 0)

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

            said = value("(defn* four [] (-> i64) 4)")
            check("a new defn* is said to be defined", said == "((defined four))", said)
            said = value("(defn* entry :cc (cc/NativeCc::C) [(a (ptr i8))] (-> (ptr i8)) (loop (bump)) a)")
            check("a thread's entry that calls a live function outside every region is warned of",
                  "(defined entry)" in said and "(warning " in said and "`app.bump` is live" in said
                  and "outside every region" in said, said)
            said = value("(defn* steady-entry :cc (cc/NativeCc::C) [(a (ptr i8))] (-> (ptr i8)) (loop (live/steady (bump))) a)")
            check("one that calls it inside a region is not", said == "((defined steady-entry))", said)
            said = value("(defn other [] (-> i64) 1)")
            check("nor is a later edit", said == "((defined other))", said)
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"eval entries: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
