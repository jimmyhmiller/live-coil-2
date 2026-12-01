#!/usr/bin/env python3
"""An interrupt cancels a compile (Jimmy, 2026-11-30: compile time is never
limited; only its client cancels it):

- a definition sent by eval whose `comptime` runs on is stopped by an
  `interrupt` of its id, read while it compiles: its client is answered
  `interrupted`, with Coil's diagnostic of where it stopped, the server goes
  on answering, the program has nothing of it, and the next edit lands;
- a macro that runs on as a definition sent by eval uses it is stopped too;
- an expression whose `comptime` runs on is stopped too;
- a request of the connection that waits behind one compiling is never
  served when it is interrupted, and answered `interrupted`;
- through `sync`: the form is said to be `cancelled`, and is not sent again
  while the file has it as it is, so the next sync does not run on, and the
  rest of a later save lands; once the form changes it is sent again, and a
  sync that asks to `retry` sends it again unchanged;
- a constant computed again after an edit landed, whose computation runs
  on, keeps its value and is marked, as one that panics is;
- a save that defines a function that runs on and a constant that runs it:
  the constant is cancelled, and the function lands;
- an interrupt that names no id cancels what compiles, whoever sent it, and
  is answered `session-idle` when nothing compiles;
- an interrupt of an id nothing compiles or runs is a mismatch, and the next
  compile is unharmed;
- an interrupt that comes while the session adopts the program's state for
  the first request, before it compiles, cancels it as it starts: by its id,
  and naming no id (research round 40);
- a form cancelled because a function its `comptime` runs runs on goes again
  when a sync sends that function fixed, and lands (research round 40).

    tests/running/cancel_compile.py         (compiler from $COIL, else `coil`)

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

(defn spin [(n i64)] (-> i64)
  (let [(mut i) 0]
    (loop (set! i (+ (load i) 1))))
  n)
(defn stuck [(x Code)] (-> Code)
  (let [(mut i) 0]
    (loop (set! i (+ (load i) 1))))
  x)
(defn base [] (-> i64) 1)
(defn seed [] (-> i64) 1)
(const S (comptime (seed)))
(defn s-now [] (-> i64) S)
(defn spin3 [(n i64)] (-> i64)
  (let [(mut i) 0]
    (loop (set! i (+ (load i) 1))))
  n)

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

# the line of the loop in `spin`, and in `stuck`
SPIN_LOOP = APP.splitlines().index("    (loop (set! i (+ (load i) 1))))") + 1
STUCK_LOOP = SPIN_LOOP + 4

PENDING: dict = {}


def until_reply(c, wanted: str, seconds: float):
    """The reply that ends the request WANTED; None when SECONDS pass first. A
    reply to another request read meanwhile is kept for it."""
    kept = PENDING.setdefault(id(c), [])
    for m in list(kept):
        if m.get("id") == wanted and "status" in m:
            kept.remove(m)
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
                kept.append(m)
                continue
            if "status" in m:
                return m
    except (TimeoutError, OSError):
        return None
    finally:
        c.socket.settimeout(60)


def ask(c, seconds: float = 60, **message):
    return until_reply(c, c.send(**message), seconds)


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[-1500:]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        # the program names its files by their real paths
        work = Path(tmp).resolve()
        app = work / "app.coil"
        app.write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        programs = []

        def start() -> int:
            """Start the program afresh: the port it serves at."""
            port_file = work / ".nrepl-port"
            port_file.unlink(missing_ok=True)
            programs.append(subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            return int(port_file.read_text().strip())

        try:
            # the first request: the session adopts the program's state for
            # it before it compiles, and an interrupt of it then cancels it as
            # it starts
            cold = nrepl.Client(start(), timeout=60)
            sent = cold.send(op="eval", code="(const C0 (comptime (spin 7)))", ns="app")
            time.sleep(0.2)
            stop = ask(cold, 20, op="interrupt", **{"interrupt-id": sent})
            check("an interrupt of the first request, as the session adopts the program's state, is done",
                  stop is not None and stop.get("status") == ["done"], stop)
            reply = until_reply(cold, sent, 120)
            check("and the request is answered `interrupted`",
                  reply is not None and "interrupted" in reply.get("status", []), reply)
            r = ask(cold, op="eval", code="(base)", ns="app")
            check("and the program goes on answering", r is not None and r.get("value") == "1", r)
            cold.close()
            programs[-1].kill()
            programs[-1].wait()

            port = start()
            a = nrepl.Client(port, timeout=60)
            b = nrepl.Client(port, timeout=60)
            sent = a.send(op="eval", code="(const C1 (comptime (spin 8)))", ns="app")
            time.sleep(0.2)
            stop = ask(b, 20, op="interrupt")
            check("an interrupt naming no id, as the session adopts the program's state, cancels the request",
                  stop is not None and stop.get("status") == ["done"], stop)
            reply = until_reply(a, sent, 120)
            check("whose client is answered `interrupted`",
                  reply is not None and "interrupted" in reply.get("status", []), reply)

            def value(c, code: str) -> str:
                r = ask(c, op="eval", code=code, ns="app")
                if r is None:
                    return "NO REPLY"
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def interrupt(c, wanted: str | None):
                extra = {} if wanted is None else {"interrupt-id": wanted}
                return ask(c, 20, op="interrupt", **extra)

            def cancelled_by(c, sent: str, wait: float = 1.0):
                """Interrupt SENT on C once it has compiled a while: the
                interrupt's reply, and SENT's."""
                time.sleep(wait)
                stop = interrupt(c, sent)
                return stop, until_reply(c, sent, 30)

            first = value(a, "(base)")
            check("the program answers", first == "1", first)

            # a definition whose comptime runs on, by eval
            sent = a.send(op="eval", code="(const N (comptime (spin 1)))", ns="app")
            stop, reply = cancelled_by(a, sent)
            check("an interrupt of an eval that compiles is read and done",
                  stop is not None and stop.get("status") == ["done"], stop)
            check("its client is answered `interrupted`",
                  reply is not None and "interrupted" in reply.get("status", []), reply)
            err = (reply or {}).get("err", "")
            check("with Coil's diagnostic, which says it was cancelled",
                  "cancel" in err, err)
            check("where it ran on: the loop in `spin`", f"app.coil:{SPIN_LOOP}" in err, err)
            check("the server goes on answering", value(b, "(+ 1 2)") == "3", value(b, "(+ 1 2)"))
            check("the program has nothing of it", value(a, "N").startswith("ERR"), value(a, "N"))
            r = ask(a, op="eval", code="(defn twice [(x i64)] (-> i64) (* 2 x))", ns="app")
            check("the next edit lands", r is not None and "(defined twice)" in r.get("value", ""), r)
            check("and runs", value(a, "(twice 4)") == "8", value(a, "(twice 4)"))

            # a macro that runs on
            sent = a.send(op="eval", code="(defn uses-stuck [] (-> i64) (stuck 5))", ns="app")
            stop, reply = cancelled_by(a, sent)
            check("a macro that runs on is cancelled, and its client answered `interrupted`",
                  stop is not None and stop.get("status") == ["done"]
                  and reply is not None and "interrupted" in reply.get("status", [])
                  and f"app.coil:{STUCK_LOOP}" in reply.get("err", ""), (stop, reply))
            check("and nothing of it lands", value(a, "(uses-stuck)").startswith("ERR"), value(a, "(uses-stuck)"))

            # an expression whose comptime runs on
            sent = a.send(op="eval", code="(+ 1 (comptime (spin 3)))", ns="app")
            stop, reply = cancelled_by(a, sent)
            check("an expression whose comptime runs on is cancelled",
                  stop is not None and stop.get("status") == ["done"]
                  and reply is not None and "interrupted" in reply.get("status", []), (stop, reply))

            # a request waiting behind one that compiles
            first = a.send(op="eval", code="(const P (comptime (spin 4)))", ns="app")
            behind = a.send(op="eval", code="(defn marked [] (-> i64) 9)", ns="app")
            time.sleep(0.5)
            stop = interrupt(a, behind)
            check("an interrupt of a request that waits behind another is done",
                  stop is not None and stop.get("status") == ["done"], stop)
            reply = until_reply(a, behind, 5)
            check("and the request is answered `interrupted` at once, not served",
                  reply is not None and "interrupted" in reply.get("status", []), reply)
            stop, reply = cancelled_by(a, first, 0.1)
            check("the one before it is cancelled", reply is not None and "interrupted" in reply.get("status", []),
                  reply)
            check("the one behind it never landed", value(a, "(marked)").startswith("ERR"), value(a, "(marked)"))

            # a constant computed again after the edit landed: sent with the
            # function it calls, it is computed in a submission of its own
            sent = a.send(op="eval", code="(defn seed [] (-> i64) (spin 6))\n(const S (comptime (seed)))", ns="app")
            stop, reply = cancelled_by(a, sent, 1.5)
            check("an interrupt as a constant is computed again after its edit landed is done",
                  stop is not None and stop.get("status") == ["done"], stop)
            check("the edit's reply says the constant was not computed again",
                  reply is not None and "(not-computed-again" in reply.get("value", "")
                  and "(redefined seed)" in reply.get("value", ""), reply)
            check("and it keeps its value", value(a, "(s-now)") == "1", value(a, "(s-now)"))
            r = ask(a, op="eval", code="(defn seed [] (-> i64) 2)\n(const S (comptime (seed)))", ns="app")
            check("computed again when the function is fixed",
                  r is not None and "(redefined seed)" in r.get("value", "")
                  and "(redefined S)" in r.get("value", ""), r)
            check("with its new value", value(a, "(s-now)") == "2", value(a, "(s-now)"))

            # an interrupt that names no id
            r = interrupt(b, None)
            check("an interrupt naming no id, with nothing compiling, is session-idle",
                  r is not None and "session-idle" in r.get("status", []), r)
            sent = a.send(op="eval", code="(const Q (comptime (spin 5)))", ns="app")
            time.sleep(1.0)
            r = interrupt(b, None)
            check("an interrupt naming no id cancels what compiles, another connection's",
                  r is not None and r.get("status") == ["done"], r)
            reply = until_reply(a, sent, 30)
            check("whose client is answered `interrupted`",
                  reply is not None and "interrupted" in reply.get("status", []), reply)

            # a stale id
            r = interrupt(a, sent)
            check("an interrupt of an id that compiles no more is a mismatch",
                  r is not None and "interrupt-id-mismatch" in r.get("status", []), r)
            r = ask(a, op="eval", code="(defn thrice [(x i64)] (-> i64) (* 3 x))", ns="app")
            check("and the next compile is unharmed", r is not None and "(defined thrice)" in r.get("value", ""), r)

            # through sync
            text = app.read_text()
            looping = "(const K (comptime (spin 2)))"
            app.write_text(text + "\n" + looping + "\n")
            k_line = len(text.splitlines()) + 2
            sent = a.send(op="sync")
            stop, reply = cancelled_by(a, sent)
            said = (reply or {}).get("value", "")
            check("a sync that compiles is cancelled by an interrupt of it",
                  stop is not None and stop.get("status") == ["done"], stop)
            check("and says the form is cancelled, with Coil's diagnostic",
                  f'(cancelled "{app}" {k_line} "K" ' in said and "cancel" in said.split("(cancelled", 1)[-1], said)
            check("not pending", "(pending " not in said, said)
            r = ask(a, 20, op="sync")
            said = (r or {}).get("value", "")
            check("the next sync does not send it again: it answers at once, and says it is cancelled",
                  r is not None and f'(cancelled "{app}" {k_line} "K" ' in said, r)
            app.write_text(app.read_text() + "(defn other [] (-> i64) 7)\n")
            r = ask(a, 20, op="sync")
            said = (r or {}).get("value", "")
            check("a later save of something else lands, and the form is said to be cancelled still",
                  "(defined other)" in said and '"K"' in said and "(cancelled " in said, said)
            check("and runs", value(a, "(other)") == "7", value(a, "(other)"))
            sent = a.send(op="sync", retry="1")
            stop, reply = cancelled_by(a, sent)
            said = (reply or {}).get("value", "")
            check("a sync that asks to retry sends it again, and it is cancelled again",
                  stop is not None and stop.get("status") == ["done"]
                  and f'(cancelled "{app}" {k_line} "K" ' in said, (stop, reply))
            app.write_text(app.read_text().replace(looping, "(const K (comptime (+ 1 2)))"))
            r = ask(a, 60, op="sync")
            said = (r or {}).get("value", "")
            check("once the form changes it is sent again, and lands", "cancelled" not in said
                  and "rejected" not in said and "pending" not in said, said)
            check("with its value", value(a, "K") == "3", value(a, "K"))

            # a save that defines the function that runs on, and the constant
            # that runs it: the constant is to blame, and the function lands
            text = app.read_text()
            app.write_text(text + "(defn spin2 [(n i64)] (-> i64)\n  (let [(mut i) 0]\n    (loop (set! i (+ (load i) 1))))\n  n)\n(const K2 (comptime (spin2 1)))\n")
            k2_line = len(text.splitlines()) + 5
            sent = a.send(op="sync")
            stop, reply = cancelled_by(a, sent)
            said = (reply or {}).get("value", "")
            check("a save whose new constant runs a new function that runs on: the constant is cancelled",
                  f'(cancelled "{app}" {k2_line} "K2" ' in said and "with the rest of its sync" not in said, said)
            check("and the function, which compiles, lands", "(defined spin2)" in said, said)

            # a constant cancelled as the program's own function runs on,
            # then the function fixed: the constant goes with it, in an edit
            # of its own once the function has landed, and is computed with
            # the function as it is fixed. (The function is the build's: a
            # comptime calling one an earlier eval or sync defined again
            # kills the process, Coil's bug, coil-bugs c50yufpwa6n.)
            app.write_text(app.read_text() + "(const K3 (comptime (spin3 4)))\n")
            sent = a.send(op="sync")
            stop, reply = cancelled_by(a, sent)
            said = (reply or {}).get("value", "")
            check("a constant whose comptime runs a function of the program that runs on is cancelled",
                  '"K3"' in said and "(cancelled " in said, said)
            app.write_text(app.read_text().replace(
                "(defn spin3 [(n i64)] (-> i64)\n  (let [(mut i) 0]\n    (loop (set! i (+ (load i) 1))))\n  n)",
                "(defn spin3 [(n i64)] (-> i64)\n  n)"))
            r = ask(a, 60, op="sync")
            said = (r or {}).get("value", "")
            check("a sync that sends the function fixed sends the constant cancelled for it again, and it lands",
                  "(redefined spin3)" in said and "(defined K3)" in said and '"K3"' not in said, said)
            check("and says nothing of the function as left out: it landed with the first edit",
                  "(pending " not in said and '"spin3"' not in said, said)
            check("computed with the function as fixed", value(a, "K3") == "4", value(a, "K3"))
            a.close()
            b.close()
        finally:
            for program in programs:
                program.kill()
                program.wait()
    print(f"cancel compile: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
