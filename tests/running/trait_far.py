#!/usr/bin/env python3
"""A trait in one module, and what takes its trait objects in another (research round 70,
`traitfar`; c856glzyycj): a struct the trait names is laid out anew, and the trait itself
gets a method, with the other module's function compiled again by the edit. Coil refused
both up to 3d147d07, as live rewrites the trait's module alone once it is checked.

    tests/running/trait_far.py         (compiler from $COIL, else `coil`)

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

TRAIT = "(deftrait Speak [Self] (speak [(self (ptr Self)) (p P)] (-> i64)))"
IMPL = "(impl Speak Dog (speak [(self (ptr Dog)) (p P)] (-> i64) (+ (.age self) (.y p))))"
FAR = f"""(module app.far)
(import "live")
(import "coil.var" :use [Var var-static])
(defstruct P [(x i64) (y i64)])
(defstruct Dog [(age i64)])
{TRAIT}
{IMPL}
(def dog (var-static Dog (Dog :age 3)))
(defn dogp [] (-> (ptr Dog)) (.cell dog))
(defn p-of [(n i64)] (-> P) (P :x 1 :y n))
"""

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "app.far" :as far)
(defn hears [(d (dyn far/Speak)) (n i64)] (-> i64) (far/speak d (far/p-of n)))
(defn now [] (-> i64) (hears (primitive/make-dyn far/Speak (far/dogp)) 40))
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop (match (time/Duration::millis 20) (Ok [d] (time/sleep d)) (Err [_] 0)))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[-1000:]!r}", flush=True)
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app").mkdir()
        (work / "app/far.coil").write_text(FAR)
        (work / "app.coil").write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app.bin", "--emit-state", "app.bin.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app.bin")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port = work / ".nrepl-port"
            for _ in range(400):
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port.read_text().strip()), timeout=120)

            def value(code: str, to: str = "app") -> str:
                r = client.eval(code, ns=to)
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            check("it runs", value("(now)") == "43", value("(now)"))
            said = value("(defstruct P [(z i64 :default 9) (x i64) (y i64)])", "app.far")
            check("a struct the trait names is laid out anew", "(changed P)" in said and "paused" not in said, said)
            check("and the other module's function reads it", value("(now)") == "43", value("(now)"))
            said = value(TRAIT.replace("(-> i64)))", "(-> i64)) (loud [(self (ptr Self))] (-> i64)))") + "\n"
                         + IMPL[:-1] + " (loud [(self (ptr Dog))] (-> i64) 100))", "app.far")
            check("the trait gets a method", "Speak" in said and "paused" not in said and "ERR" not in said, said)
            check("and what took its objects still does", value("(now)") == "43", value("(now)"))
            said = value("(defn hears [(d (dyn far/Speak)) (n i64)] (-> i64) (+ (far/loud d) (far/speak d (far/p-of n))))")
            check("the other module calls the new method", "(redefined hears)" in said and value("(now)") == "143", said + value("(now)"))
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"trait far: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
