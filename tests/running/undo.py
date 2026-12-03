#!/usr/bin/env python3
"""An edit that pauses a function, and what undoes it (research round 60).

A paused function waits until it is redefined, and sent again unchanged counts
(SPEC.md A1). By `eval` that is the client's to send. A sync's files say the
function as it is: a save that undoes what paused it sends it again, and it goes
on. It stayed paused, with nothing said and nothing more to send.

- what a paused function no longer checked against, put back: a parameter, a
  return type, a method's types, a struct's field, a sum's variant, a global's
  or a constant's type;
- by a save it goes on, also with the program's loop waiting on it; by an eval
  once it is sent again;
- one still paused for the same reason is not said again by an edit of
  something else, nor does it keep a change that lands whole from landing.

    tests/running/undo.py         (compiler from $COIL, else `coil`)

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
(import "coil.primitive" :as primitive)
(import "coil.var" :use [Var var-static])

(defstruct P [(x i64) (y i64 :default 2)])
(def p (var-static P (P :x 1)))
(defsum S (A [(n i64)]) (B))
(def s (var-static S (A 4)))
(defstruct Q [(x i64)])
(def q (var-static Q (Q :x 6)))
(const K 7)
(def g (var-static i64 8))
(def ticks (var-static i64 0))
(defn f [(n i64)] (-> i64) (+ n 1))
(defn r [] (-> i64) 3)
(impl Q (m [(v (ptr Q))] (-> i64) (.x v)))
(defn uses-f [] (-> i64) (f 1))
(defn uses-r [] (-> i64) (+ (r) 1))
(defn uses-y [] (-> i64) (.y (.cell p)))
(defn uses-b [] (-> i64) (match (load (.cell s)) (A [n] n) (B [] 0)))
(defn uses-m [] (-> i64) (Q::m (.cell q)))
(defn uses-k [] (-> i64) (+ K 1))
(defn uses-g [] (-> i64) (+ 1 (primitive/load (.cell g))))
(defn unrelated [] (-> i64) 1)
(defn turn [] (-> i64) (do (uses-f) (primitive/store! (.cell ticks) (+ 1 (primitive/load (.cell ticks)))) 0))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (live/steady (turn))
    (match (time/Duration::millis 5)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

# what is changed, what that pauses, its value, and the text as it was
UNDONE = [
    ("a parameter", "uses-f", "2", "(defn f [(n i64)] (-> i64) (+ n 1))", "(defn f [(n i64) (k i64)] (-> i64) (+ n k))"),
    ("a return type", "uses-r", "4", "(defn r [] (-> i64) 3)", "(defn r [] (-> bool) true)"),
    ("a field", "uses-y", "2", "(defstruct P [(x i64) (y i64 :default 2)])", "(defstruct P [(x i64)])"),
    ("a variant", "uses-b", "4", "(defsum S (A [(n i64)]) (B))", "(defsum S (A [(n i64)]) (B) (C))"),
    ("a method's types", "uses-m", "6", "(impl Q (m [(v (ptr Q))] (-> i64) (.x v)))",
     "(impl Q (m [(v (ptr Q)) (k i64)] (-> i64) (+ k (.x v))))"),
    ("a constant's type", "uses-k", "8", "(const K 7)", "(const K true)"),
    ("a global's type", "uses-g", "9", "(def g (var-static i64 8))", "(def g (var-static bool true))"),
]


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[-1000:]!r}")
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
            port = work / ".nrepl-port"
            for _ in range(400):
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port.read_text().strip()), timeout=60)

            def value(code: str) -> str:
                r = client.eval(code, ns="app")
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def sync() -> str:
                return client.request(op="sync").get("value", "")

            def turning() -> bool:
                before = value("(primitive/load (.cell ticks))")
                time.sleep(0.3)
                return value("(primitive/load (.cell ticks))") != before

            for what, user, wanted, was, now in UNDONE:
                # a variant taken away says what its values become
                for how in ("eval",) if what == "a variant" else ("eval", "sync"):
                    def send(old: str, new: str) -> str:
                        if how == "eval":
                            return value(new)
                        app.write_text(APP.replace(was, new))
                        return sync()

                    check(f"{what}, by {how}: before it", value(f"({user})") == wanted, value(f"({user})"))
                    said = send(was, now)
                    check(f"{what}, by {how}: changed, it pauses {user}", f"(paused {user} " in said, said)
                    if user == "uses-f":
                        check(f"{what}, by {how}: the loop waits", not turning(), "it turns")
                    again = value(f"(defn unrelated [] (-> i64) {2 if how == 'eval' else 3})")
                    check(f"{what}, by {how}: another edit says nothing of it", again == "((redefined unrelated))", again)
                    if user != "uses-r":
                        again = value("(defn r [(z i64)] (-> i64) z)\n(defn uses-r [] (-> i64) (r 1))")
                        check(f"{what}, by {how}: nor one that gives another function other types",
                              "paused" not in again and "(retyped r)" in again, again)
                        value("(defn r [] (-> i64) 3)\n(defn uses-r [] (-> i64) (+ (r) 1))")
                    said = send(now, was + ("\n(live/becomes S C (B))" if what == "a variant" else ""))
                    if how == "sync":
                        check(f"{what}, by {how}: put back, {user} goes on",
                              f"(recompiled {user})" in said and "paused" not in said, said)
                    else:
                        check(f"{what}, by {how}: it is put back", not said.startswith("ERR") and "paused" not in said, said)
                        own = next(line for line in APP.splitlines() if line.startswith(f"(defn {user} "))
                        again = value(own)
                        check(f"{what}, by {how}: and {user} goes on, sent again unchanged",
                              again == f"((redefined {user}))", again)
                    got = value(f"({user})")
                    check(f"{what}, by {how}: and answers", got == wanted or (user == "uses-y" and got == "2"), got)
                    if user == "uses-f":
                        check(f"{what}, by {how}: the loop goes on", turning(), "it stands")
                    app.write_text(APP)
                    sync()

            # a change that lands whole, with a function paused already
            value("(defn f [(n i64) (k i64)] (-> i64) (+ n k))")
            app.write_text(APP.replace("(defn f [(n i64)] (-> i64) (+ n 1))", "(defn f [(n i64) (k i64)] (-> i64) (+ n k))"))
            sync()
            client.request(op="hold")
            app.write_text(app.read_text().replace("(defstruct Q [(x i64)])", "(defstruct Q [(x i64) (z i64 :default 1)])"))
            said = client.request(op="land").get("value", "")
            check("a held change lands whole with a function paused before it", "(changed Q)" in said, said)
            client.close()
        except (OSError, EOFError, TimeoutError) as error:
            check("the program goes on", False, (repr(error), program.poll()))
        finally:
            program.kill()
            program.wait()
    print(f"undo: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
