#!/usr/bin/env python3
"""What is computed at compile time with a live function, as an edit lays out anew a type
the function is given (research round 69, live-coil-2-bugs c7wny6ast7m), is what a build
of the program says it is. Until the edit has landed, the function's cell holds its code
as it was, and the compiler's call of it would pass it a value as it is now: another
number, or the end of the program.

- a constant keeps the value it has until the edit has landed, and is computed then;
- a function that computes something so in its body is left to be compiled then;
- one sent with the type, by eval or in a save, is computed after it, or is refused as it
  is sent with the type, and lands once the type has;
- a constant that has the type in it is refused.

    tests/running/computed.py [NAME…]         (compiler from $COIL, else `coil`)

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

P = "(defstruct P [(a i64) (b i64)])"
P_MORE = "(defstruct P [(z i64 :default 9) (a i64) (b i64)])"
P_AGAIN = "(defstruct P [(a i64) (z i64 :default 9) (y i64 :default 8) (b i64)])"
HERE_P = "(let [(mut here) (P :a 1 :b 2)] ({} (mut here){}))"

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])
%s
(defn base [(p (ptr P))] (-> i64) (+ 500 (+ (* 10 (.a p)) (.b p))))
(defn wrap [(p (ptr P))] (-> i64) (base p))
(defn by-value [(p P)] (-> i64) (+ 500 (+ (* 10 (.a p)) (.b p))))
(defstruct D [(k i64)])
(impl D (m [(self (ptr D)) (p (ptr P))] (-> i64) (+ (.k self) (base p))))
(def p (var-static P (P :a 3 :b 4)))
(const K (comptime %s))
(const W (comptime %s))
(const V (comptime (by-value (P :a 1 :b 2))))
(const M (comptime (let [(mut d) (D :k 7) (mut here) (P :a 1 :b 2)] (m (mut d) (mut here)))))
(const PLUS (+ K 1))
(const SIZE (primitive/sizeof P))
(defn constants [] (-> i64) (+ (+ (+ K W) (+ V M)) PLUS))
(defn inside [(q (ptr P))] (-> i64) (+ (* 1000 (.a q)) (comptime %s)))
(defn size [] (-> i64) (primitive/cast i64 SIZE))
;more

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
""" % (P, HERE_P.format("base", ""), HERE_P.format("wrap", ""), HERE_P.format("base", ""))


def main() -> int:
    failures = []
    chosen = sys.argv[1:]

    def run(what: str, more: str, steps) -> None:
        if chosen and not any(c in what for c in chosen):
            return
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            app = work / "app.coil"
            text = APP.replace(";more", more)
            app.write_text(text)
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
            build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            if build.returncode != 0:
                print(f"FAIL {what}: the program builds\n{build.stdout}{build.stderr}")
                failures.append(what)
                return
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wrong, at = [], ""
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=60)
                for step in steps:
                    if step[0] == "save":
                        for old, new in step[1]:
                            assert old in text, old
                            text = text.replace(old, new)
                        app.write_text(text)
                        at, wanted = "a save", step[2]
                        said = client.request(op="sync", seconds=60).get("value", "")
                    else:
                        at, wanted = step
                        r = client.eval(at, ns="app", seconds=60)
                        said = r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
                    if not (said == wanted if isinstance(wanted, str) else all((w[1:] not in said) if w.startswith("-") else (w in said) for w in wanted)):
                        wrong.append((at[:130], wanted, said[:600]))
                client.close()
            except (OSError, EOFError) as error:
                wrong.append((repr(error), program.poll(), at))
            finally:
                program.kill()
                program.wait()
            print(("FAIL " if wrong else "ok   ") + what, flush=True)
            if wrong:
                for w in wrong[:4]:
                    print(f"     {w}")
                failures.append(what)

    # K, W, V 512 each, M 519, PLUS 513
    right = [("(constants)", "2568"), ("(inside (.cell p))", "3512")]
    for how in ("eval", "save"):
        def lay(old, new):
            return (new, ["(changed P)"]) if how == "eval" else ("save", [(old, new)], ["(changed P)"])
        run(f"laid out anew, and again, and back, by {how}", "", [
            *right, ("(size)", "16"), lay(P, P_MORE), *right, ("(size)", "24"), lay(P_MORE, P_AGAIN), *right, ("(size)", "32"),
            lay(P_AGAIN, P), *right, ("(size)", "16")])
    other_k = "(const W (comptime (+ 100 " + HERE_P.format("base", "") + ")))"
    new_n = "(const N (comptime " + HERE_P.format("base", "") + "))"
    other_inside = "(defn inside [(q (ptr P))] (-> i64) (+ (* 2000 (.a q)) (comptime " + HERE_P.format("base", "") + ")))"
    old_k = "(const W (comptime " + HERE_P.format("wrap", "") + "))"
    old_inside = "(defn inside [(q (ptr P))] (-> i64) (+ (* 1000 (.a q)) (comptime " + HERE_P.format("base", "") + ")))"
    # W 612
    run("a constant sent with it", "", [(P_MORE + "\n" + other_k, ["(changed P)"]), ("(constants)", "2668"), ("(inside (.cell p))", "3512")])
    run("a constant sent before it", "", [(other_k + "\n" + P_MORE, ["(changed P)"]), ("(constants)", "2668"), ("(inside (.cell p))", "3512")])
    run("a constant saved with it", "", [("save", [(P, P_MORE), (old_k, other_k)], ["(changed P)"]), ("(constants)", "2668"), ("(inside (.cell p))", "3512")])
    run("a new constant sent with it", "", [
        (P_MORE + "\n" + new_n, ["not-implemented", "`N`"]), *right, (P_MORE, ["(changed P)"]), (new_n, ["(defined N)"]), ("N", "512"), *right])
    reader = "(defn of-n [] (-> i64) (+ N 1))"
    run("a new constant saved with it", "", [
        ("save", [(P, P_MORE), ("(defn size [] ", new_n + "\n(defn size [] ")], ["(changed P)", "(defined N)", "-pending", "-rejected"]), ("N", "512"), *right])
    run("a new constant saved with it, and what reads it", "", [
        ("save", [(P, P_MORE), ("(defn size [] ", new_n + "\n" + reader + "\n(defn size [] ")], ["(changed P)", "(defined N)", "(defined of-n)", "-pending", "-rejected"]),
        ("(of-n)", "513"), *right])
    run("one saved with it that does not compile", "", [
        ("save", [(P, P_MORE), ("(defn size [] ", "(const N (comptime (+ (nothing) " + HERE_P.format("base", "") + ")))\n(defn size [] ")], ["(changed P)", "pending", "nothing"]), *right])
    run("a function sent with it", "", [
        (P_MORE + "\n" + other_inside, ["not-implemented", "`inside`"]), *right, (P_MORE, ["(changed P)"]), (other_inside, ["(redefined inside)"]),
        ("(inside (.cell p))", "6512"), ("(constants)", "2568")])
    run("a function saved with it", "", [
        ("save", [(P, P_MORE), (old_inside, other_inside)], ["(changed P)", "(redefined inside)", "-pending", "-rejected"]), ("(inside (.cell p))", "6512"), ("(constants)", "2568")])
    run("a constant that has one in it", "(defn mk [] (-> P) (P :a 1 :b 2))\n(const C (comptime (mk)))\n(defn of-c [] (-> i64) (.b C))", [
        ("(of-c)", "2"), (P_MORE, ["not-implemented", "app.C"]), ("(of-c)", "2"), *right])
    # with no live code in it, it is computed as the edit lands
    run("one computed with none of the program's functions", "(const A (comptime (let [(mut here) (P :a 1 :b 2)] (+ (.a here) (* 10 (.b here))))))", [
        ("A", "21"), (P_MORE, ["(changed P)"]), ("A", "21"), *right])

    print(f"computed: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
