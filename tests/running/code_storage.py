#!/usr/bin/env python3
"""Storage a live function owns that starts with a function's address
(`(primitive/alloc-static T … (primitive/fnptr-of f) …)`), under an edit that lays a type
out anew (research round 72, c90f4vtq4fg): it is refused, or what the storage holds is
right afterwards. The program is asked after each edit, and has to live.

    tests/running/code_storage.py     (compiler from $COIL, else `coil`)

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

P1, P2 = "(defstruct P [(x i64) (y i64)])", "(defstruct P [(z i64 :default 77) (x i64) (y i64)])"
F = "(fnptr (cc/NativeCc::C) [i64] P)"
OPS1, OPS2 = ("(defstruct Ops [(f (ptr i8)) (n i64) (p (ptr P))])",
              "(defstruct Ops [(m i64 :default 9) (f (ptr i8)) (n i64) (p (ptr P))])")
PLAIN1, PLAIN2 = ("(defstruct Plain [(f (fnptr (cc/NativeCc::C) [i64] i64)) (n i64)])",
                  "(defstruct Plain [(m i64 :default 9) (f (fnptr (cc/NativeCc::C) [i64] i64)) (n i64)])")
ONE = "(defn one [(k i64)] (-> i64) (+ k 1))\n"
CASTED = "(primitive/cast (ptr i8) (primitive/fnptr-of one))"
OPS = (OPS1 + "\n(def there (var-static P (P :x 3 :y 4)))\n" + ONE
       + f"(defn ops [] (-> (ptr Ops)) (primitive/alloc-static Ops (Ops :f {CASTED} :n 5 :p (primitive/cast (ptr P) 0))))\n"
       + "(defn use [] (-> i64) (+ (.n (ops)) (primitive/call-ptr (primitive/cast (fnptr (cc/NativeCc::C) [i64] i64) (.f (ops))) 10)))\n"
       + "(defn point! [] (-> i64) (do (set! (.p (ops)) (.cell there)) (set! (.n (ops)) 6) 0))\n"
       + "(defn pointed [] (-> i64) (.y (.p (ops))))\n")

# what it is; the program; a list of steps: what is sent, what its reply has (or what it has
# not, after a `!`), what is asked then, and what that gives
CASES = [
    ("a function that returns a struct by value",
     f"(defn make [(k i64)] (-> P) (P :x k :y (+ k 1)))\n"
     f"(defn held [] (-> (ptr {F})) (primitive/alloc-static {F} (primitive/fnptr-of make)))\n"
     "(defn use [] (-> i64) (.y (primitive/call-ptr (primitive/load (held)) 1)))\n",
     [("0", "0", "(use)", "2"), (P2, "needs-migration", "(use)", "2"), (P2, "needs-migration", "(use)", "2")]),
    ("a function's address in a struct",
     PLAIN1 + "\n" + ONE
     + "(defn kept [] (-> (ptr Plain)) (primitive/alloc-static Plain (Plain :f (primitive/fnptr-of one) :n 5)))\n"
     + "(defn use [] (-> i64) (primitive/call-ptr (.f (kept)) (.n (kept))))\n"
     + "(defn more! [] (-> i64) (do (set! (.n (kept)) 8) 0))\n",
     [("(more!)", "0", "(use)", "9"), (PLAIN2, "(changed Plain)", "(use)", "9"), (PLAIN1, "(changed Plain)", "(use)", "9"),
      ("(defn one [(k i64)] (-> i64) (+ k 100))", "(redefined one)", "(use)", "108")]),
    ("a cast address in a struct, laid out anew", OPS,
     [("(point!)", "0", "(use)", "17"), (OPS2, "needs-migration", "(use)", "17"),
      (OPS2 + "\n(live/unreached Ops)", "(changed Ops)", "(use)", "16"),
      (OPS1 + "\n(live/unreached Ops)", "(changed Ops)", "(use)", "16")]),
    ("a pointer beside a cast address, what it points at laid out anew", OPS,
     [("(point!)", "0", "(pointed)", "4"), (P2, "needs-migration", "(pointed)", "4"),
      ("(defn one [(k i64)] (-> i64) (+ k 2))", "(redefined one)", "(use)", "18")]),
    # nothing in it is of the struct, and the function is called as it was (research round 73,
    # c9ehps5z8x4): with the function's address put there again, it is called as it is
    ("the cast address of a function that returns the struct laid out anew",
     "(defstruct Raw [(f (ptr i8)) (n i64)])\n(defstruct Away [(k i64)])\n"
     + "(defn make [(k i64)] (-> P) (P :x k :y (+ k 1)))\n"
     + "(defn raw [] (-> (ptr Raw)) (primitive/alloc-static Raw (Raw :f (primitive/cast (ptr i8) (primitive/fnptr-of make)) :n 5)))\n"
     + f"(defn use [] (-> i64) (.y (primitive/call-ptr (primitive/cast {F} (.f (raw))) (.n (raw)))))\n"
     + "(defn again! [] (-> i64) (do (set! (.f (raw)) (primitive/cast (ptr i8) (primitive/fnptr-of make))) 0))\n",
     [("0", "0", "(use)", "6"), (P2, "needs-migration", "(use)", "6"), (P2, "takes or answers `app.P`", "(use)", "6"),
      ("(defstruct Away [(j i64 :default 1) (k i64)])", "(changed Away)", "(use)", "6"),
      (P2 + "\n(live/migrate (again!))", "(changed P)", "(use)", "6"),
      (P1 + "\n(live/unreached P)", "(changed P)", "(do (again!) (use))", "6")]),
    # what it answers has the struct in it (c9glewuydqp)
    ("the cast address of a function that returns an option of the struct",
     "(defstruct Raw [(f (ptr i8)) (n i64)])\n"
     + "(defn make [(k i64)] (-> (Option P)) (Some (P :x k :y (+ k 1))))\n"
     + "(defn raw [] (-> (ptr Raw)) (primitive/alloc-static Raw (Raw :f (primitive/cast (ptr i8) (primitive/fnptr-of make)) :n 5)))\n"
     + "(defn use [] (-> i64) (match (primitive/call-ptr (primitive/cast (fnptr (cc/NativeCc::C) [i64] (Option P)) (.f (raw))) (.n (raw))) (Some [v] (.y v)) (None [] -1)))\n",
     [("0", "0", "(use)", "6"), (P2, "needs-migration", "(use)", "6")]),
    ("the cast address of a function that returns a generic of the struct",
     "(defstruct Raw [(f (ptr i8)) (n i64)])\n(defstruct Two [T] [(a T) (b T)])\n"
     + "(defn make [(k i64)] (-> (Two P)) (Two [P] :a (P :x k :y 1) :b (P :x 2 :y (+ k 1))))\n"
     + "(defn raw [] (-> (ptr Raw)) (primitive/alloc-static Raw (Raw :f (primitive/cast (ptr i8) (primitive/fnptr-of make)) :n 5)))\n"
     + "(defn use [] (-> i64) (let [t (primitive/call-ptr (primitive/cast (fnptr (cc/NativeCc::C) [i64] (Two P)) (.f (raw))) (.n (raw)))] (.y (.b t))))\n",
     [("0", "0", "(use)", "6"), (P2, "needs-migration", "(use)", "6")]),
    # it is given where one is, and reads it itself, as it is: nothing is refused
    ("the cast address of a function that is given a pointer to the struct",
     "(defstruct Raw [(f (ptr i8)) (n i64)])\n(def p (Var :cell (primitive/alloc-static P (P :x 3 :y 4))))\n"
     + "(defn read [(v (ptr P))] (-> i64) (.y v))\n"
     + "(defn raw [] (-> (ptr Raw)) (primitive/alloc-static Raw (Raw :f (primitive/cast (ptr i8) (primitive/fnptr-of read)) :n 5)))\n"
     + "(defn use [] (-> i64) (primitive/call-ptr (primitive/cast (fnptr (cc/NativeCc::C) [(ptr P)] i64) (.f (raw))) (.cell p)))\n",
     [("0", "0", "(use)", "4"), (P2, "(changed P)", "(use)", "4"), (P1, "(changed P)", "(use)", "4")]),
    # nothing casts the address back, so nothing calls it: it is said, and no more
    ("the cast address of a function nothing calls through it",
     "(defn make [(k i64)] (-> P) (P :x k :y (+ k 1)))\n"
     + "(defn raw [] (-> (ptr (ptr i8))) (primitive/alloc-static (ptr i8) (primitive/cast (ptr i8) (primitive/fnptr-of make))))\n"
     + "(defn use [] (-> i64) (if (= (primitive/cast i64 (primitive/load (raw))) 0) 0 (.y (make 5))))\n",
     [("0", "0", "(use)", "6"), (P2, "(cast-reaches app.P)", "(use)", "6")]),
]


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[-1200:]!r}", flush=True)
            failures.append(what)

    for name, text, steps in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "app.coil").write_text(
                '(module app)\n(import "live.api" :as live)\n(import "coil.primitive" :as primitive)\n(import "coil.cc" :as cc)\n'
                '(import "coil.time" :as time)\n(import "coil.var" :use *)\n' + P1 + "\n" + text
                + "(defn step [] (-> i64) 0)\n"
                + "(defn* main [] (-> i64) (loop (live/steady (step)) (match (time/Duration::millis 10) (Ok [d] (time/sleep d)) (Err [_] 0))) 0)\n")
            env = dict(os.environ, LIVE_WATCH="0", COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_STATE=str(work / "app.state"))
            build = subprocess.run([COIL, "build", "app.coil", "--use", "live", "--use", "live.nrepl", "-o", "app", "--emit-state", "app.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            check(f"{name}: it builds live", build.returncode == 0, build.stdout + build.stderr)
            if build.returncode:
                continue
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=60)

                def value(code: str) -> str:
                    r = client.eval(code, ns="app")
                    return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

                for n, (sent, has, ask, gives) in enumerate(steps):
                    said = value(sent)
                    got = value(ask)
                    check(f"{name}: step {n + 1}", has in said and got == gives, (said, got))
                client.close()
            except (OSError, EOFError, TimeoutError) as error:
                check(f"{name}: the program lives ({error!r})", False, program.poll())
            finally:
                program.kill()
                program.wait()
    print(f"code storage: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
