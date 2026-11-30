#!/usr/bin/env python3
"""nREPL's `interrupt` stops an expression that runs on (research round 23):

- an expression that never ends has the program to itself, and every eval and
  edit waits behind it, saying which expression it is and for how long; an
  `interrupt` with its id stops it at its next call of a live function, its
  client is answered `interrupted`, and the program is let go;
- an expression that waited on a paused function and went on after it was
  defined again runs inside a region: an edit that waits for it names it, and
  an `interrupt` stops it the same way;
- an `interrupt` of an id nothing runs is answered `interrupt-id-mismatch`.

    tests/running/interrupt.py         (compiler from $COIL, else `coil`)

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
(import "coil.var" :use [Var var-static])

(defstruct Other [(n i64)])
(def other (var-static Other (Other :n 1)))
(def ticks (Var :cell (primitive/alloc-static i64)))

(defn nap [(ms i64)] (-> i64)
  (match (time/Duration::millis ms)
    (Ok [d] (match (time/sleep d) (Ok [_] 0) (Err [_] 0)))
    (Err [_] 0)))
(defn spin [] (-> i64) (loop (nap 10)) 0)
(defn f [] (-> i64) 1)
(defn g [] (-> i64) (+ (f) 1))
(defn tick [] (-> i64) (primitive/store! (.cell ticks) (+ (primitive/load (.cell ticks)) 1)) 0)
(defn ticks-now [] (-> i64) (primitive/load (.cell ticks)))
(defn other-n [] (-> i64) (.n (.cell other)))

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (live/steady (tick))
    (match (time/Duration::millis 5)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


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
            client = nrepl.Client(port, timeout=60)
            side = nrepl.Client(port, timeout=60)

            def value(c, code: str) -> str:
                r = c.eval(code, ns="app")
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            def until_reply(c, wanted: str, seconds: float):
                """The reply that ends the request WANTED, and what was said meanwhile;
                None for the reply when SECONDS pass first."""
                notes = ""
                deadline = time.monotonic() + seconds
                try:
                    while True:
                        left = deadline - time.monotonic()
                        if left <= 0:
                            return None, notes
                        c.socket.settimeout(left)
                        m = c.receive()
                        if m.get("id") != wanted:
                            continue
                        if "status" in m:
                            return m, notes
                        notes += m.get("err", "")
                except (TimeoutError, OSError):
                    return None, notes
                finally:
                    c.socket.settimeout(60)

            check("interrupt is among the ops", "interrupt" in client.request(op="describe").get("ops", {}), "")
            r = side.request(op="interrupt", **{"interrupt-id": "nothing"})
            check("an interrupt of an id nothing runs is a mismatch",
                  "interrupt-id-mismatch" in r.get("status", []), str(r))

            # an expression that never ends
            spinning = client.send(op="eval", code="(spin)", ns="app")
            time.sleep(0.3)
            waiting = side.send(op="eval", code="(defstruct Other [(pad i64 :default 0) (n i64)])", ns="app")
            reply, notes = until_reply(side, waiting, 6)
            check("an edit waits behind it, saying which expression it is",
                  reply is None and f"the expression sent as `{spinning}`" in notes
                  and "nREPL's interrupt stops it" in notes, f"{reply} {notes}")
            # on the connection that sent it, as an nREPL client sends it: ids
            # are a client's own (research round 24)
            stop = client.send(op="interrupt", **{"interrupt-id": spinning})
            r, _ = until_reply(client, stop, 20)
            check("an interrupt of it is done", r is not None and r.get("status") == ["done"], str(r))
            reply, _ = until_reply(client, spinning, 20)
            check("and its client is answered `interrupted`",
                  reply is not None and "interrupted" in reply.get("status", []), str(reply))
            reply, _ = until_reply(side, waiting, 30)
            check("the edit that waited lands", reply is not None and "(changed Other)" in reply.get("value", ""),
                  str(reply))
            check("expressions run again", value(client, "(other-n)") == "1", value(client, "(other-n)"))

            # an expression that went on after a paused function was defined again
            said = value(client, "(defn f [(x i64)] (-> i64) x)")
            check("an edit to f's signature pauses g", "(paused g" in said, said)
            resumed = client.send(op="eval", code="(do (g) (spin))", ns="app")
            reply, _ = until_reply(client, resumed, 20)
            check("an expression that calls g is answered `paused`",
                  reply is not None and reply.get("ex") == "paused", str(reply))
            said = value(side, "(defn g [] (-> i64) (+ (f 5) 1))")
            check("g is defined again, and the expression goes on", "(redefined g)" in said, said)
            time.sleep(0.3)
            waiting = side.send(op="eval", code="(defstruct Other [(n i64)])", ns="app")
            reply, notes = until_reply(side, waiting, 6)
            check("an edit waits for it, naming it and how long it has been in its region",
                  reply is None and f"the expression sent as `{resumed}`" in notes and " ms;" in notes
                  and "for 0 ms" not in notes, f"{reply} {notes}")
            other = nrepl.Client(port, timeout=60)
            r = other.request(op="interrupt", **{"interrupt-id": resumed})
            check("an interrupt from another connection does not stop it",
                  "interrupt-id-mismatch" in r.get("status", []), str(r))
            other.close()
            stop = client.send(op="interrupt", **{"interrupt-id": resumed})
            r, _ = until_reply(client, stop, 20)
            check("an interrupt of it is done", r is not None and r.get("status") == ["done"], str(r))
            reply, _ = until_reply(side, waiting, 30)
            check("the edit that waited lands", reply is not None and "(changed Other)" in reply.get("value", ""),
                  str(reply))
            first = value(client, "(ticks-now)")
            time.sleep(0.3)
            check("the program ticks", value(client, "(ticks-now)") != first, first)
            side.close()
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"interrupt: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
