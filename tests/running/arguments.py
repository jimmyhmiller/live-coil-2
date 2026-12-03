#!/usr/bin/env python3
"""What a macro writes in an argument of `+` with three or more is live's to see as it
is anywhere (research round 65; bugs/unexpanded_argument, live-coil-factory-bugs
c7rbzis5w7a): a loop there is stopped by an interrupt, and storage a macro asks for
there is kept as the function's body is edited.

Coil e3918d5b hands live the program with such an argument as it is written, its macros
not expanded, so neither is seen; the reference is right.

    tests/running/arguments.py         (compiler from $COIL, else `coil`)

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
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(defn counted [(n Code)] (-> Code) `(let [c (primitive/alloc-static i64 ~n)] (primitive/store! c (+ (primitive/load c) 1)) (primitive/load c)))
(defn two [] (-> i64) (+ (counted 10) 0))
(defn three [] (-> i64) (+ 0 (counted 10) 0))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""
ENDLESS = "(let [(mut i) 0] (while (< (load i) 9000000000000000) (set! i (+ (load i) 1))) (load i))"


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[-600:]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1

        def program():
            (work / ".nrepl-port").unlink(missing_ok=True)
            p = subprocess.Popen([str(work / "app")], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(400):
                if (work / ".nrepl-port").exists() and (work / ".nrepl-port").read_text().strip():
                    break
                time.sleep(0.05)
            return p, nrepl.Client(int((work / ".nrepl-port").read_text().strip()), timeout=20)

        p, c = program()
        try:
            def value(code: str) -> str:
                r = c.eval(code, ns="app")
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
            for name, form in (("two", "(defn two [] (-> i64) (+ (counted 10) (- 0 0)))"),
                               ("three", "(defn three [] (-> i64) (+ 0 (counted 10) (- 0 0)))")):
                value(f"({name})")
                value(form)
                said = value(f"({name})")
                check(f"storage a macro asks for in an argument of `+` of {name} is kept", said == "12", said)
        finally:
            p.kill()
            p.wait()

        for what, code in (("two", f"(+ 1 {ENDLESS})"), ("three", f"(+ 1 {ENDLESS} 2)")):
            p, c = program()
            try:
                sent = c.send(op="eval", code=code, ns="app")
                time.sleep(3)
                c.request(op="interrupt", seconds=15, **{"interrupt-id": sent})
                said = c.eval("(+ 1 2)", ns="app").get("value")
                check(f"a loop in an argument of `+` of {what} is interrupted, and the program answers", said == "3", said)
            except (OSError, EOFError) as error:
                check(f"a loop in an argument of `+` of {what} is interrupted, and the program answers", False, repr(error))
            finally:
                p.kill()
                p.wait()

    print(f"arguments: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
