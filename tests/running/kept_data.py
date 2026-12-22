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
  function as it is now;
- the rest of what a program can go on holding (live-research's r48 probe): a
  literal in an array, a trait object's table, a pointer to an anonymous
  function or to an instance of a generic, an expression's static storage, a
  thread running an anonymous function. Each is stored by a function already
  defined once, whose later code is retired whole (a first definition's has
  its stub too, and is kept for that), and by an expression after one like it
  has run (a session's first has instances its printer uses, and is kept for
  those).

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

# what is made: its global and reader, how it is stored in the global HOLD, how
# it is read, and what that answers
KINDS = {
    "array": ('(def HOLD (var-static (array (slice u8) 2) ["x" "y"]))',
              '(primitive/store! (.cell HOLD) ["zero-kept" "one-kept"])',
              "(+ (primitive/cast i64 (get (get (get HOLD) 1) 0)) (primitive/cast i64 (get (get (get HOLD) 1) 7)))",
              str(ord("o") + ord("t"))),
    "dyn": ("(def HOLD (Var :cell (primitive/alloc-static (dyn Speak))))",
            "(primitive/store! (.cell HOLD) (primitive/make-dyn Speak (.cell the-dog)))",
            "(speak (primitive/load (.cell HOLD)))", "603"),
    "anonymous": ("(def HOLD (var-static (fnptr (cc/NativeCc::C) [i64] i64) (primitive/fnptr-of plus1)))",
                  "(primitive/store! (.cell HOLD) (fn [x] (+ x 100)))",
                  "(primitive/call-ptr (get HOLD) 7)", "107"),
    "instance": ("(def HOLD (var-static (fnptr (cc/NativeCc::C) [i64] i64) (primitive/fnptr-of plus1)))",
                 "(primitive/store! (.cell HOLD) (primitive/fnptr-of same [i64]))",
                 "(primitive/call-ptr (get HOLD) 7)", "7"),
    "static": ("(def HOLD (Var :cell (primitive/alloc-static (ptr i64))))",
               "(let [c (primitive/alloc-static i64)] (primitive/store! c 4242) (primitive/store! (.cell HOLD) c))",
               "(primitive/load (primitive/load (.cell HOLD)))", "4242"),
}
WAYS = ["function", "expression"]

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.time" :as time)
(import "coil.thread" :as thread)
(import "coil.var" :use [Var var-static])
""" + "".join(f'''(def {n} (var-static (slice u8) "start"))
(defn set-{n} [(s (slice u8))] (-> i64) (primitive/store! (.cell {n}) s) 0)
(defn get-{n} [] (-> (slice u8)) (primitive/load (.cell {n})))
''' for n in NAMES) + """(deftrait Speak [Self] (speak [(self (ptr Self))] (-> i64)))
(defstruct Dog [(age i64)])
(impl Speak Dog (speak [(self (ptr Dog))] (-> i64) (+ 600 (.age self))))
(def the-dog (var-static Dog (Dog :age 3)))
(defn plus1 [(x i64)] (-> i64) (+ x 1))
(defn same [T] [(x T)] (-> T) x)
(def worker (Var :cell (primitive/alloc-static thread/Thread)))
(def ticks (Var :cell (primitive/alloc-static i64)))
(defn ticked [] (-> i64) (primitive/load (.cell ticks)))
""" + "".join(f"{made[0].replace('HOLD', f'{kind}-{way}')}\n(defn read-{kind}-{way} [] (-> i64) {made[2].replace('HOLD', f'{kind}-{way}')})\n(defn make-{kind} [] (-> i64) 5)\n"
              if way == "function" else
              f"{made[0].replace('HOLD', f'{kind}-{way}')}\n(defn read-{kind}-{way} [] (-> i64) {made[2].replace('HOLD', f'{kind}-{way}')})\n"
              for kind, made in KINDS.items() for way in WAYS) + """(def hook (Var :cell (primitive/alloc-static (fnptr (cc/NativeCc::C) [i64] i64))))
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
        program = c = None
        silent = False  # it stopped answering: nothing more is asked of it

        def start() -> None:
            """Start the program afresh, so what one kind breaks is not the next's."""
            nonlocal program, c, silent
            stop()
            silent = False
            port_file = work / ".nrepl-port"
            port_file.unlink(missing_ok=True)
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=30)

        def stop() -> None:
            if program is not None:
                program.kill()
                program.wait()

        try:
            start()

            def value(code: str) -> str:
                nonlocal silent
                if silent:
                    return f"NO REPLY (earlier), program exit {program.poll()}"
                try:
                    r = c.eval(code, ns="app", seconds=30)
                except OSError as error:
                    silent = True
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

            # the rest of what a program can go on holding
            def churn() -> None:
                for i in range(12):
                    value(f'(defn other [] (-> i64) (len "{i}-{"Z" * 300}"))')
                    value("(other)")

            for kind, (_, store, _, wanted) in KINDS.items():
                for way in WAYS:
                    start()
                    make = store.replace("HOLD", f"{kind}-{way}")
                    by = f"{kind}, by {'a' if way == 'function' else 'an'} {way}"
                    if way == "function":
                        said = value(f"(defn make-{kind} [] (-> i64) {make} 0)")
                        check(f"one is stored: {by}", f"(redefined make-{kind})" in said
                              and value(f"(make-{kind})") == "0", said)
                        value(f"(defn make-{kind} [] (-> i64) 0)")
                    else:
                        value(f"(do {make} 0)")  # one like it, first
                        value("(defn other [] (-> i64) 2)")
                        said = value(f"(do {make} 0)")
                        check(f"one is stored: {by}", said == "0", said)
                    churn()
                    seen = value(f"(read-{kind}-{way})")
                    check(f"and is as it was once its code is replaced: {by}", seen == wanted, seen)

            start()
            value("(defn work [] (-> i64) 5)")
            said = value("""(defn work [] (-> i64)
  (do (thread/Thread::spawn (.cell worker)
        (fn [arg] (do (loop (primitive/store! (.cell ticks) (+ (primitive/load (.cell ticks)) 1))
                            (match (time/Duration::millis 2) (Ok [d] (time/sleep d)) (Err [_] 0)))
                      arg))
        (primitive/cast (ptr i8) 0))
      0))""")
            check("a function starts a thread on an anonymous function",
                  ("(redefined work)" in said or "(defined work)" in said) and value("(work)") == "0", said)
            value("(defn work [] (-> i64) 0)")
            churn()
            first = value("(ticked)")
            time.sleep(0.5)
            check("and the thread goes on once its code is replaced",
                  first.isdigit() and value("(ticked)") != first and program.poll() is None,
                  (first, value("(ticked)"), program.poll()))
        finally:
            stop()
    print(f"kept data: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
