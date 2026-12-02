#!/usr/bin/env python3
"""What code stored in the program outlives the code (research round 48,
live-coil-2-bugs c6nixijn9qz): the program goes on pointing at a string
literal a function or an expression stored, after the function is defined
again or deleted and after any number of edits, and reads what was stored
(coexist: no freed memory, no invented value).

- a literal stored by a function an edit defined, then defined again;
- one stored by a function then deleted;
- one stored by a function as the program was built, then defined again;
- one stored by an expression;
- a function value saved before its function is defined again calls the
  function as it is now.

    tests/running/kept_data.py         (compiler from $COIL, else `coil`)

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

NAMES = ["edited", "deleted", "built", "said"]

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])
""" + "".join(f'''(def {n} (var-static (slice u8) "start"))
(defn set-{n} [(s (slice u8))] (-> i64) (primitive/store! (.cell {n}) s) 0)
(defn get-{n} [] (-> (slice u8)) (primitive/load (.cell {n})))
''' for n in NAMES) + """(def hook (Var :cell (primitive/alloc-static (fnptr (cc/C) [i64] i64))))
(defn plus [(x i64)] (-> i64) (+ x 41))
(defn save-hook [] (-> i64) (primitive/store! (.cell hook) (primitive/fnptr-of plus)) 0)
(defn call-hook [(x i64)] (-> i64) (primitive/call-ptr (primitive/load (.cell hook)) x))
(defn from-build [] (-> i64) (set-built "kept from the build"))
(defn other [] (-> i64) 1)

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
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
            print(f"     got {str(seen)[-800:]!r}")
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
        program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=60)

            def value(code: str) -> str:
                try:
                    r = c.eval(code, ns="app", seconds=120)
                except OSError as error:
                    return f"NO REPLY ({error}), program exit {program.poll()}"
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            check("a function an edit defines stores a literal",
                  "(defined by-edit)" in value('(defn by-edit [] (-> i64) (set-edited "kept from an edit"))')
                  and value("(by-edit)") == "0", value("(get-edited)"))
            check("so does one that will be deleted",
                  "(defined to-go)" in value('(defn to-go [] (-> i64) (set-deleted "kept from one deleted"))')
                  and value("(to-go)") == "0", value("(get-deleted)"))
            check("and one as the program was built", value("(from-build)") == "0", value("(get-built)"))
            check("and an expression", value('(set-said "kept from an expression")') == "0", value("(get-said)"))
            check("a function value is saved", value("(save-hook)") == "0", value("(call-hook 1)"))

            said = value("(defn by-edit [] (-> i64) 0)")
            check("the first is defined again", "(redefined by-edit)" in said, said)
            said = value("(live/delete to-go)")
            check("the second is deleted", "(deleted to-go)" in said, said)
            said = value("(defn from-build [] (-> i64) 0)")
            check("the third is defined again", "(redefined from-build)" in said, said)
            said = value("(defn plus [(x i64)] (-> i64) (+ x 100))")
            check("the saved value's function is defined again", "(redefined plus)" in said, said)

            wanted = {"edited": "kept from an edit", "deleted": "kept from one deleted",
                      "built": "kept from the build", "said": "kept from an expression"}

            def read() -> dict:
                return {n: value(f"(get-{n})") for n in NAMES}

            seen = read()
            check("the program reads what each stored, once its code is replaced", seen == wanted, seen)
            for i in range(20):
                value(f"(defn other [] (-> i64) {i + 2})")
                value(f'(len "{"x" * 50}{i}")')
            seen = read()
            check("and after twenty more edits and expressions", seen == wanted, seen)
            check("and the saved value calls the function as it is now", value("(call-hook 1)") == "101",
                  value("(call-hook 1)"))
        finally:
            program.kill()
            program.wait()
    print(f"kept data: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
