#!/usr/bin/env python3
"""What a constant computes at compile time follows the files (research round
41, live-coil-2-bugs c52gy0qn248):

- a sync that defines a function again, and nothing else, computes again the
  constants of the files whose compile-time code reaches it, directly or
  through a function that calls it, once the edit has landed, and compiles
  again what reads them: the program's constants are what the files compute;
- a sync with nothing to send says nothing, and a constant computed from no
  function is left as it is;
- a constant new to the program, in a save or an eval that defines again the
  function it computes with, is computed with the function as it is defined
  now, not as the program had it;
- an eval that defines the function alone keeps the constant's value, as
  before (tests/scenarios/constants_again.scn, "Keeps old value");
- a computation again that runs on is cancelled by an interrupt of the sync:
  the function lands, the reply names each constant not computed again
  (research round 42), they keep their values, and the function fixed
  computes them again.

    tests/running/sync_constants.py         (compiler from $COIL, else `coil`)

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
(import "coil.time" :as time)

(defn fsum [(n i64)] (-> i64) (let [(mut t) 0] (for [i (range 0 n)] (set! t (+ (load t) i))) (load t)))
(defn g [(n i64)] (-> i64) (fsum n))
(defn seed [] (-> i64) 1)
(const S (comptime (fsum 6)))
(const U (comptime (g 6)))
(const L 3)
(defn probe [] (-> i64) (+ S U))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

DOUBLED = "(set! t (+ (load t) i i))"
SINGLE = "(set! t (+ (load t) i))"


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[-1500:]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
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
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=120)

            def value(code: str) -> str:
                r = c.eval(code, ns="app")
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            def sync() -> str:
                return c.request(op="sync").get("value", "")

            check("the program answers", value("(probe)") == "30", value("(probe)"))

            app.write_text(APP.replace(SINGLE, DOUBLED))
            said = sync()
            check("a sync that defines the function again says the constants it reaches are computed again",
                  "(redefined fsum)" in said and "(redefined S)" in said and "(redefined U)" in said
                  and "(recompiled probe)" in said and "(redefined L)" not in said, said)
            check("the constant is what the file computes", value("S") == "30", value("S"))
            check("and the one computed through a function that calls it", value("U") == "30", value("U"))
            check("and what reads them reads that", value("(probe)") == "60", value("(probe)"))
            check("a constant computed from no function is as it was", value("L") == "3", value("L"))
            said = sync()
            check("a sync with nothing to send says nothing", said == "()", said)

            # a new constant in the save that defines its function again
            text = app.read_text().replace("(defn seed [] (-> i64) 1)", "(defn seed [] (-> i64) 5)")
            app.write_text(text + "(const T (comptime (seed)))\n")
            said = sync()
            check("a new constant in the save that defines its function again lands",
                  "(redefined seed)" in said and "(defined T)" in said, said)
            check("computed with the function as the save gives it", value("T") == "5", value("T"))

            # by eval
            r = c.eval("(defn seed [] (-> i64) 7)\n(const V (comptime (seed)))", ns="app")
            check("a new constant sent by eval with its function defined again lands",
                  "(redefined seed)" in r.get("value", "") and "(defined V)" in r.get("value", ""), r)
            check("computed with the function as the eval gives it", value("V") == "7", value("V"))
            r = c.eval("(defn seed [] (-> i64) 9)", ns="app")
            check("an eval that defines the function alone says only that", r.get("value") == "((redefined seed))", r)
            check("and the constant keeps its value", value("V") == "7", value("V"))

            # the function made to run on: what is computed again with it is
            # cancelled, and each such constant is named
            looping = "(let [(mut t) 0] (loop (set! t (+ (load t) 1))) (load t))"
            doubled = "(let [(mut t) 0] (for [i (range 0 n)] (set! t (+ (load t) i i))) (load t))"
            text = app.read_text()
            app.write_text(text.replace(doubled, looping))
            sent = c.send(op="sync")
            time.sleep(1.5)
            stop = c.request(op="interrupt", **{"interrupt-id": sent})
            reply = None
            while reply is None:
                m = c.receive()
                if m.get("id") == sent and "status" in m:
                    reply = m
            said = reply.get("value", "")
            check("an interrupt of the sync as it computes the constants again is done",
                  stop.get("status") == ["done"], stop)
            check("the function lands, and the reply names each constant not computed again",
                  "(redefined fsum)" in said and '(not-computed-again "' in said
                  and " S" in said.split("(not-computed-again", 1)[-1]
                  and " U" in said.split("(not-computed-again", 1)[-1], said)
            check("they keep their values", value("S") == "30" and value("U") == "30", (value("S"), value("U")))
            app.write_text(text.replace(doubled, "(let [(mut t) 0] (for [i (range 0 n)] (set! t (+ (load t) i i i))) (load t))"))
            said = sync()
            check("the function fixed computes them again",
                  "(redefined S)" in said and "(redefined U)" in said, said)
            check("with it", value("S") == "45" and value("U") == "45", (value("S"), value("U")))
        finally:
            program.kill()
            program.wait()
    print(f"sync constants: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
