#!/usr/bin/env python3
"""nREPL's `interrupt`, further (research round 24):

- ids are a client's own: two connections whose expressions are both `1`
  are two, and an interrupt on one stops its own only;
- an expression interrupted while it waits for the program, behind another,
  runs nothing of itself;
- an expression that loops calling no live function stops at a turn of its
  loop, written as `loop`, `for` or `while-let`, in its own code or in a
  function of the program it calls; `for`'s forms are as they were;
- one stopped holding a lock of the program's leaves it locked, as its defers
  do not run: its reply says so, and an edit that then waits on a thread held
  in its region says which expression was stopped;
- an edit is not interrupted: it lands whole, and its connection reads an
  interrupt sent after it once it has.

    tests/running/interrupt_more.py         (compiler from $COIL, else `coil`)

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
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.sync" :as sync)
(import "coil.var" :use [Var var-static])

(defstruct Other [(n i64)])
(def other (var-static Other (Other :n 1)))
(def ticks (Var :cell (primitive/alloc-static i64)))
(def tight (Var :cell (primitive/alloc-static i64)))
(def marks (Var :cell (primitive/alloc-static i64)))
(def uselock (Var :cell (primitive/alloc-static i64)))
(def mu (Var :cell (primitive/alloc-static sync/Mutex)))

(defn nap [(ms i64)] (-> i64)
  (match (time/Duration::millis ms)
    (Ok [d] (match (time/sleep d) (Ok [_] 0) (Err [_] 0)))
    (Err [_] 0)))
(defn spin [] (-> i64) (loop (nap 10)) 0)
(defn setup [] (-> i64) (match (sync/Mutex::init (.cell mu)) (Ok [_] 0) (Err [_] 1)))
(defn locked-spin [] (-> i64)
  (match (lock! (.cell mu)) (Ok [_] 0) (Err [_] 0))
  (defer (match (unlock! (.cell mu)) (Ok [_] 0) (Err [_] 0)))
  (primitive/store! (.cell uselock) 1)
  (spin))
(defn tick [] (-> i64)
  (when (= (primitive/load (.cell uselock)) 1)
    (match (lock! (.cell mu)) (Ok [_] 0) (Err [_] 0))
    (match (unlock! (.cell mu)) (Ok [_] 0) (Err [_] 0))
    0)
  (primitive/store! (.cell ticks) (+ (primitive/load (.cell ticks)) 1))
  0)
(defn marks-now [] (-> i64) (primitive/load (.cell marks)))
(defn busy [] (-> i64) (loop (primitive/store! (.cell tight) (+ (primitive/load (.cell tight)) 1))) 0)
(defn tight-now [] (-> i64) (primitive/load (.cell tight)))

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (live/steady (tick))
    (match (time/Duration::millis 5)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


PENDING: dict = {}


def until_reply(c, wanted: str, seconds: float):
    """The reply that ends the request WANTED, and what was said meanwhile;
    None for the reply when SECONDS pass first. A reply to another request
    read meanwhile is kept for it."""
    notes = ""
    kept = PENDING.setdefault(id(c), [])
    for m in list(kept):
        if m.get("id") == wanted:
            kept.remove(m)
            if "status" in m:
                return m, notes
            notes += m.get("err", "")
    deadline = time.monotonic() + seconds
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None, notes
            c.socket.settimeout(left)
            m = c.receive()
            if m.get("id") != wanted:
                kept.append(m)
                continue
            if "status" in m:
                return m, notes
            notes += m.get("err", "")
    except (TimeoutError, OSError):
        return None, notes
    finally:
        c.socket.settimeout(60)


def interrupt(c, wanted: str):
    stop = c.send(op="interrupt", **{"interrupt-id": wanted})
    reply, _ = until_reply(c, stop, 20)
    return reply


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     {seen[-1500:]}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        built = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if built.returncode != 0:
            print(f"FAIL the program builds\n{built.stdout}{built.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                port = work / ".nrepl-port"
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            port = int((work / ".nrepl-port").read_text().strip())
            a = nrepl.Client(port, timeout=60)
            b = nrepl.Client(port, timeout=60)

            def value(c, code: str) -> str:
                r = c.eval(code, ns="app")
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            check("the lock is made", value(a, "(setup)") == "0", "")

            # two connections, one id each: a's runaway, and b's expression behind it
            a.count = 0
            b.count = 0
            runaway = a.send(op="eval", code="(spin)", ns="app")
            time.sleep(0.3)
            queued = b.send(op="eval", code="(do (primitive/store! (.cell marks) 1) (marks-now))", ns="app")
            check("both are sent as the same id", runaway == queued, f"{runaway} {queued}")
            time.sleep(0.3)
            r = interrupt(b, queued)
            check("an interrupt on b's connection is of b's expression", r is not None and r.get("status") == ["done"],
                  str(r))
            reply, _ = until_reply(a, runaway, 2)
            check("and a's runs on", reply is None, str(reply))
            r = interrupt(a, runaway)
            check("an interrupt on a's connection stops a's", r is not None and r.get("status") == ["done"], str(r))
            reply, _ = until_reply(a, runaway, 20)
            check("a's client is answered `interrupted`", reply is not None and "interrupted" in reply.get("status", []),
                  str(reply))
            reply, _ = until_reply(b, queued, 20)
            check("b's expression, interrupted while it waited, is answered `interrupted`",
                  reply is not None and "interrupted" in reply.get("status", []), str(reply))
            check("and ran nothing of itself", value(a, "(marks-now)") == "0", value(a, "(marks-now)"))

            # a loop that calls no live function
            looping = a.send(op="eval", code="(loop (primitive/store! (.cell tight) (+ (primitive/load (.cell tight)) 1)))",
                             ns="app")
            time.sleep(0.3)
            r = interrupt(a, looping)
            reply, _ = until_reply(a, looping, 20)
            check("a loop that calls no live function stops at a turn of it",
                  reply is not None and "interrupted" in reply.get("status", []), str(reply))
            check("and expressions run again", value(a, "(+ 1 2)") == "3", value(a, "(+ 1 2)"))

            # for's forms, which a turn's interrupt point leaves as they are
            for code, want in [("(let [(mut t) 0] (for [i (range 0 10)] (set! t (+ (load t) i))) (load t))", "45"),
                               ("(let [(mut t) 0] (for [x (range 0 10)] (set! t (+ (load t) x))) (load t))", "45"),
                               ("(let [(mut t) 0] (while-let [(Some [n]) (if (< (load t) 5) (Some 1) (None))] (set! t (+ (load t) n))) (load t))", "5"),
                               ("(let [(mut t) 0] (when true (for [i (range 0 4)] (set! t (+ (load t) i)))) (load t))", "6")]:
                check(f"{code} = {want}", value(a, code) == want, value(a, code))

            # a while-let in the expression, and a loop in a function of the
            # program, that call no live function
            for code in ["(while-let [(Some [n]) (Some 1)] (primitive/store! (.cell tight) n))", "(busy)"]:
                looping = a.send(op="eval", code=code, ns="app")
                time.sleep(0.3)
                r = interrupt(a, looping)
                reply, _ = until_reply(a, looping, 20)
                check(f"{code} stops at a turn of its loop", reply is not None and "interrupted" in reply.get("status", []),
                      str(reply))

            # an edit whose migration runs
            editing = a.send(op="eval", code="(defstruct Other [(pad i64 :default 0) (n i64)]) (live/migrate (nap 1500))",
                             ns="app")
            time.sleep(0.5)
            r = interrupt(b, editing)
            check("an interrupt of an edit from another connection is a mismatch",
                  r is not None and "interrupt-id-mismatch" in r.get("status", []), str(r))
            r = interrupt(a, editing)
            check("one on its own connection is read once the edit has landed, and is a mismatch",
                  r is not None and "interrupt-id-mismatch" in r.get("status", []), str(r))
            reply, _ = until_reply(a, editing, 30)
            check("the edit lands whole", reply is not None and "(changed Other)" in reply.get("value", ""),
                  str(reply))

            # an interrupt that comes as the request is answered (research
            # round 49): nothing of it is left to stop, and nothing is said to
            # have been
            wrong = []
            for i in range(40):
                sent = a.send(op="eval", code=f"(defn quick [] (-> i64) {i})", ns="app")
                reply, _ = until_reply(a, sent, 30)
                r = interrupt(a, sent)
                if r is None or "interrupt-id-mismatch" not in r.get("status", []):
                    wrong.append((i, r))
            check("an interrupt of an edit just answered is a mismatch, each of 40 times", not wrong, str(wrong[:3]))

            # a lock left held
            locking = a.send(op="eval", code="(locked-spin)", ns="app")
            time.sleep(0.5)
            r = interrupt(a, locking)
            reply, _ = until_reply(a, locking, 20)
            check("an expression stopped holding a lock is answered `interrupted`, saying its defers did not run",
                  reply is not None and "interrupted" in reply.get("status", [])
                  and "defers did not run" in reply.get("err", ""), str(reply))
            waiting = b.send(op="eval", code="(defstruct Other [(n i64)])", ns="app")
            reply, notes = until_reply(b, waiting, 7)
            check("an edit waits on the thread held in its region, and says which expression was stopped",
                  reply is None and f"the expression sent as `{locking}` was interrupted" in notes, notes)
            a.close()
            b.close()
        finally:
            program.kill()
            program.wait()
    print(f"interrupt more: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
