#!/usr/bin/env python3
"""Code the compiler runs at compile time for an edit (a `comptime` that calls
a live function) takes nothing of live's gate: no region, no place, no lock.
A compile-time failure (a cancel, a panic, the stack spent) ends the
compiler's thread wherever it is, and a lock it held would stay held, the
program's requests all waiting on it (research round 44, live-coil-2-bugs
c5auqy8x4ff). Coil says which thread that is (`jit-compile-time-thread?`):

- a constant computed with a live function says nothing on standard error:
  no edit lands under a compile, so the function did not run "outside a
  region";
- a function that panics at compile time fails the compile, by eval or as a
  sync computes a constant again (coil-bugs c53xgcgpyw9): the program goes
  on, and the constant keeps its value;
- a paused function called at compile time fails the compile, saying which:
  its redefinition cannot land before the compile ends, so it cannot wait;
- endless recursion at compile time, interrupted at any point of it or left
  to spend its stack, is answered, and the program goes on answering.

    tests/running/compile_thread.py         (compiler from $COIL, else `coil`)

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
(const S (comptime (fsum 6)))
(defn f [] (-> i64) 1)
(defn g [] (-> i64) (+ (f) 1))
(defn rec [(n i64)] (-> i64) (+ 1 (rec (+ n 1))))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

FSUM = "(let [(mut t) 0] (for [i (range 0 n)] (set! t (+ (load t) i))) (load t))"
PANICS = '(if (> n 0) (panic "no") 0)'
OUTSIDE = "ran outside a region"


def send(c, **message):
    """The id of MESSAGE, sent; None when the program no longer listens."""
    try:
        return c.send(**message)
    except OSError:
        return None


KEPT: list = []


def until_reply(c, wanted: str | None, seconds: float):
    """The reply that ends the request WANTED, or None when SECONDS pass. A
    reply to another request read meanwhile is kept for it."""
    if wanted is None:
        return None
    for m in list(KEPT):
        if m.get("id") == wanted and "status" in m:
            KEPT.remove(m)
            return m
    deadline = time.monotonic() + seconds
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            c.socket.settimeout(left)
            m = c.receive()
            if m.get("id") != wanted:
                KEPT.append(m)
                continue
            if "status" in m:
                return m
    except (TimeoutError, OSError):
        return None
    finally:
        c.socket.settimeout(60)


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
        errors = work / "stderr.txt"
        with errors.open("w") as sink:
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=sink)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=120)

            def ask(code: str, seconds: float = 120):
                return until_reply(c, send(c, op="eval", code=code, ns="app"), seconds)

            def value(code: str) -> str:
                r = ask(code)
                if r is None:
                    return "NO REPLY"
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def answers() -> bool:
                return value("(+ 1 2)") == "3"

            # a constant computed with a live function
            said = value("(const T (comptime (fsum 4)))")
            check("a constant computed with a live function lands", "(defined T)" in said, said)
            check("with its value", value("T") == "6", value("T"))
            app.write_text(APP.replace("(for [i (range 0 n)] (set! t (+ (load t) i)))",
                                       "(for [i (range 0 n)] (set! t (+ (load t) i i)))"))
            def sync() -> str:
                r = until_reply(c, send(c, op="sync"), 120)
                return "NO REPLY" if r is None else r.get("value", "")

            said = sync()
            check("a sync computes the constant again", "(redefined S)" in said, said)
            check("with the function as the file has it", value("S") == "30", value("S"))
            check("and nothing is said of the function running outside a region",
                  OUTSIDE not in errors.read_text(), errors.read_text())

            # a panic at compile time
            r = ask("(defn boom [(n i64)] (-> i64) (if (> n 0) (panic \"no\") 0))\n(const B (comptime (boom 1)))")
            check("a constant whose function panics at compile time is refused",
                  r is not None and "eval-error" in r.get("status", []), r)
            check("and the program goes on", answers(), value("(+ 1 2)"))
            check("with nothing of it", value("B").startswith("ERR"), value("B"))
            app.write_text(APP.replace(FSUM, PANICS))
            reply = until_reply(c, send(c, op="sync"), 120)
            said = (reply or {}).get("value", "")
            check("a sync whose constant's function now panics is answered", reply is not None, reply)
            check("and names the constant it did not compute again",
                  "not-computed-again" in said and " S" in said, said)
            check("the program goes on after it", answers(), value("(+ 1 2)"))
            check("and the constant keeps its value", value("S") == "30", value("S"))
            app.write_text(APP)
            said = sync()
            check("the function fixed computes it again", "(redefined S)" in said, said)
            check("with its value", value("S") == "15", value("S"))

            # endless recursion at compile time
            r = ask("(const R (comptime (rec 0)))", 120)
            check("endless recursion at compile time is refused once its stack is spent",
                  r is not None and "eval-error" in r.get("status", []), r)
            check("and the program goes on", answers(), value("(+ 1 2)"))
            for k, wait in enumerate([0.05, 0.2, 0.4, 0.5, 0.6, 0.8, 1.0]):
                sent = send(c, op="eval", code=f"(const R{k} (comptime (rec 0)))", ns="app")
                time.sleep(wait)
                stop = (until_reply(c, send(c, op="interrupt", **{"interrupt-id": sent}), 60)
                        if sent is not None else None)
                check(f"an interrupt {wait} s into it is answered", stop is not None, stop)
                reply = until_reply(c, sent, 60)
                check(f"and so is the compile ({wait} s)",
                      reply is not None and ("interrupted" in reply.get("status", [])
                                             or "eval-error" in reply.get("status", [])), reply)
                check(f"and the program goes on ({wait} s)", answers(), value("(+ 1 2)"))
            # a paused function called at compile time fails the compile
            said = value("(defn f [(x i64)] (-> i64) x)")
            check("an edit to f's signature pauses g", "(paused g" in said, said)
            began = time.monotonic()
            r = ask("(const P (comptime (g)))", 60)
            check("a constant computed with a paused function is refused, not left waiting",
                  r is not None and "eval-error" in r.get("status", []), r)
            check("at once", time.monotonic() - began < 30, time.monotonic() - began)
            check("saying which function was paused",
                  "is paused, and code run at compile time called it" in errors.read_text(),
                  errors.read_text())
            check("and saying it to the client, in the eval's error (research round 47)",
                  "live: `app.g` is paused, and code run at compile time called it" in (r or {}).get("err", ""),
                  r)
            check("and the program goes on", answers(), value("(+ 1 2)"))
            check("with nothing of it", value("P").startswith("ERR"), value("P"))
            sent = send(c, op="eval", code="(const P2 (comptime (g)))", ns="app")
            time.sleep(0.05)
            stop = (until_reply(c, send(c, op="interrupt", **{"interrupt-id": sent}), 60)
                    if sent is not None else None)
            reply = until_reply(c, sent, 60)
            check("an interrupt as it calls the paused function, and the compile, are answered",
                  stop is not None and reply is not None, (stop, reply))
            check("and the program goes on after them", answers(), value("(+ 1 2)"))
            # a save whose constant calls the paused function: its record says why
            app.write_text(APP + "(const Q (comptime (g)))\n")
            said = sync()
            check("a sync whose constant calls a paused function says why, in the form's record",
                  "is paused, and code run at compile time called it" in said, said)
            app.write_text(APP)
            said = value("(defn f [] (-> i64) 1)\n(defn g [] (-> i64) (+ (f) 1))")
            check("f and g defined again land", "(retyped f)" in said and "(redefined g)" in said, said)
            check("and g runs", value("(g)") == "2", value("(g)"))

            # a function deleted pauses its caller: the same at compile time
            said = value("(defn helper [] (-> i64) 4)\n(defn uses-helper [] (-> i64) (helper))")
            check("a helper and its caller land", "(defined helper)" in said, said)
            said = value("(live/delete helper)")
            check("deleting the helper pauses its caller", "(paused uses-helper" in said, said)
            r = ask("(const Z (comptime (uses-helper)))", 60)
            check("a constant computed with the paused caller is refused",
                  r is not None and "eval-error" in r.get("status", []), r)
            check("and the program goes on after it", answers(), value("(+ 1 2)"))

            # and after that failure, which was live's own code's, the stack
            # spent at compile time still fails the compile
            r = ask("(const RZ (comptime (rec 0)))", 60)
            check("after it, endless recursion at compile time is still refused",
                  r is not None and "eval-error" in r.get("status", []), r)
            check("and the program goes on", answers(), value("(+ 1 2)"))
            said = value("(defn after [] (-> i64) 9)")
            check("an edit lands after them", "(defined after)" in said, said)
            check("and runs", value("(after)") == "9", value("(after)"))
            check("nothing anywhere says a function ran outside a region",
                  OUTSIDE not in errors.read_text(), errors.read_text())
        finally:
            program.kill()
            program.wait()
    print(f"compile thread: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
