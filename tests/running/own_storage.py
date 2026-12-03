#!/usr/bin/env python3
"""A live function's own storage, `(primitive/alloc-static i64)`, is its own
whatever edits it has (research round 63): redefined, deleted and put back some
edits later, or given other types and then its own, with the code edits retired
given back in between, it goes on counting from where it was.

    tests/running/own_storage.py         (compiler from $COIL, else `coil`)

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

LAID_OUT = "(defstruct P [(z i64 :default 77) (x i64) (y i64)])"

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.alloc" :use [malloc-allocator])
(import "coil.arraylist" :use *)
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.var" :use [Var var-static])

(defstruct P [(x i64) (y i64)])
(def p (var-static P (P :x 1 :y 2)))

(defn y-of [(v P)] (-> i64) (.y v))
(defn make [(k i64)] (-> P) (P :x k :y (+ k 1)))
(defn there [(v (ptr P))] (-> (ptr P)) v)
;globals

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

    def run(what: str, held: str, steps) -> None:
        """STEPS of a program that holds HELD: each a form and what its reply has."""

        def check(said: str, ok: bool, seen) -> None:
            print(("ok   " if ok else "FAIL ") + what + ": " + said)
            if not ok:
                print(f"     got {str(seen)[-1200:]!r}")
                failures.append(what)

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "app.coil").write_text(APP.replace(";globals", held))
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
            build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            if build.returncode != 0:
                check("builds", False, build.stdout + build.stderr)
                return
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=120)
                for code, *wanted in steps:
                    r = client.eval(code, ns="app")
                    said = r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
                    ok = said == wanted[0] if code == "(use)" else all(w in said for w in wanted)
                    check(f"{code[:60]!r} answers {wanted}", ok, said)
                client.close()
            except (OSError, EOFError) as error:
                check("the program goes on", False, (repr(error), program.poll()))
            finally:
                program.kill()
                program.wait()

    tally = "(defn %s [] (-> i64) (let [c (primitive/alloc-static i64)] (primitive/store! c (+ %d (primitive/load c))) (primitive/load c)))"
    others = [(f"(defn other [] (-> i64) {k})", "other)") for k in range(4)] + [("(+ 1 2)", "3")]
    use = "(defn use [] (-> i64) (built))"
    run("redefined", tally % ("built", 1) + use, [
        ("(use)", "1"), ("(use)", "2"), (tally % ("built", 10), "(redefined built)"), ("(use)", "12"), *others,
        (tally % ("built", 100), "(redefined built)"), ("(use)", "112")])
    run("deleted, and put back some edits later", tally % ("built", 1) + use, [
        ("(use)", "1"), ("(live/delete built)", "(deleted built)"), *others,
        (tally % ("built", 10), "(defined built)"), ("(use)", "11")])
    run("redefined, deleted and put back", tally % ("built", 1) + use, [
        ("(use)", "1"), (tally % ("built", 5), "(redefined built)"), ("(use)", "6"), ("(live/delete built)", "(deleted built)"),
        *others, (tally % ("built", 10), "(defined built)"), ("(use)", "16")])
    run("given other types, and its own back", tally % ("built", 1) + use, [
        ("(use)", "1"), ("(defn built [(q i64)] (-> i64) q)", "(retyped built)"), *others,
        (tally % ("built", 10), "(retyped built)"), (use, "(redefined use)"), ("(use)", "11")])
    run("of a function an edit defined", "(defn use [] (-> i64) 0)", [
        (tally % ("fresh", 1), "(defined fresh)"), (use.replace("built", "fresh"), "(redefined use)"), ("(use)", "1"),
        (tally % ("fresh", 10), "(redefined fresh)"), ("(use)", "11"), *others,
        (tally % ("fresh", 100), "(redefined fresh)"), ("(use)", "111")])

    print(f"own storage: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
