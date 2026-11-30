#!/usr/bin/env python3
"""Two edits against a thread parked on a paused function (research round 22):

- an edit that gives the function another signature is refused, as
  `old-code-in-use`: the thread is in code that calls it as it was, and could
  not go on. Defined again with the signature it had, it lands, and the
  thread goes on; the edit that retypes it lands after;
- an edit that lays out anew a type a paused method uses, and only compiles
  the method again, waits for the parked thread as for any other, and says
  so; it is no fault of live. Defining the method again lands ahead of it,
  and then it lands.

    tests/running/paused_more.py         (compiler from $COIL, else `coil`)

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

(defstruct Counter [(n i64)])
(def kept (var-static Counter (Counter :n 5)))
(def ticks (Var :cell (primitive/alloc-static i64)))
(def seen (Var :cell (primitive/alloc-static i64)))

(defn f [] (-> i64) 1)
(defn g [] (-> i64) (+ (f) 1))
(defn h [] (-> i64) (* (g) 10))
(impl Counter (twice [(c (ptr Counter))] (-> i64) (* 2 (+ (.n c) (f)))))
(defn viamethod [] (-> i64) (Counter::twice (.cell kept)))
(defn tick [] (-> i64)
  (primitive/store! (.cell seen) (h))
  (primitive/store! (.cell ticks) (+ (primitive/load (.cell ticks)) 1))
  0)
(defn ticks-now [] (-> i64) (primitive/load (.cell ticks)))
(defn seen-now [] (-> i64) (primitive/load (.cell seen)))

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

            def ev(code: str) -> dict:
                return client.eval(code, ns="app")

            def value(code: str) -> str:
                r = ev(code)
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            def moving() -> bool:
                first = value("(ticks-now)")
                time.sleep(0.3)
                return value("(ticks-now)") != first

            check("the program ticks", moving(), value("(ticks-now)"))
            # a paused method an expression waits on, and an edit that compiles it again
            said = value("(defn f [(x i64)] (-> i64) x)")
            check("f's signature changes, pausing g and twice", "(paused g" in said and "twice" in said, said)
            said = value("(defn g [] (-> i64) (+ (f 5) 1))")
            check("g is fixed at once", "(redefined g)" in said, said)
            r = ev("(viamethod)")
            check("an expression that calls the paused method is answered `paused`", r.get("ex") == "paused", str(r))
            other = nrepl.Client(port, timeout=60)
            wanted = other.send(op="eval", code="(defstruct Counter [(pad i64 :default 0) (n i64)])", ns="app")
            notes = ""
            reply = None
            began = time.monotonic()
            while time.monotonic() - began < 20:
                m = other.receive()
                if m.get("id") != wanted:
                    continue
                if "status" in m:
                    reply = m
                    break
                notes += m.get("err", "")
                if "waiting on the paused function" in notes:
                    break
            check("an edit to Counter, which compiles twice again, waits for the parked expression",
                  reply is None and "waiting on the paused function" in notes and "fault of live" not in notes,
                  f"{notes} {reply}")
            said = value("(impl Counter (twice [(c (ptr Counter))] (-> i64) (* 2 (+ (.n c) (f 1)))))")
            check("defining twice again lands ahead of it", "twice" in said and "ERR" not in said, said)
            while reply is None:
                m = other.receive()
                if m.get("id") == wanted and "status" in m:
                    reply = m
            check("and then the edit to Counter lands", "(changed Counter)" in reply.get("value", ""), str(reply))
            check("the method reads the Counter as it was kept", value("(viamethod)") == "12", value("(viamethod)"))
            other.close()
            said = value("(defn f [] (-> i64) 1)")
            check("an edit to f's signature pauses g", "(paused g" in said, said)
            time.sleep(0.3)
            # the program thread is parked on g now, and an expression waits for it
            r = ev("(defn g [(a i64)] (-> i64) (+ (f) a)) (defn h [] (-> i64) (* (g 7) 10))")
            check("an edit that gives g another signature, while a thread waits on it, is refused",
                  r.get("ex") == "old-code-in-use", str(r))
            check("saying the thread could not go on, and what to send first",
                  "with the signature it had first" in r.get("err", ""), r.get("err", ""))
            said = value("(defn g [] (-> i64) (+ (f) 2))")
            check("g defined again with the signature it had lands", "(redefined g)" in said, said)
            check("and the thread goes on", moving(), value("(ticks-now)"))
            check("into the new g", value("(seen-now)") == "30", value("(seen-now)"))
            said = value("(defn g [(a i64)] (-> i64) (+ (f) a)) (defn h [] (-> i64) (* (g 7) 10))")
            check("then the retype lands", "(retyped g)" in said and "(redefined h)" in said, said)
            check("and the thread runs it", moving() and value("(seen-now)") == "80", value("(seen-now)"))

            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"paused more: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
