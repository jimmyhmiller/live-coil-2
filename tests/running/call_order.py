#!/usr/bin/env python3
"""A thread that calls a function an edit left to be compiled when it is called
waits for the compiler in the middle of its region: only what the compiler has
for it lands meanwhile (research round 70).

- A call is answered as of when it was sent: not by an edit sent after it on
  the same connection, just after a struct with many users was laid out anew.
- A region of the program's own that calls such a function finds what it has
  read before the call as it was: one version of a function, before and after.
- Threads of the program, calls and edits, of functions and of the struct, from
  several connections at once: each is answered, and the program goes on.

    tests/running/call_order.py         (compiler from $COIL, else `coil`)

Exit 0 when each holds.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import nrepl  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")

USERS = 30
LAYOUTS = ["(defstruct P [(a i64) (b i64)])", "(defstruct P [(z i64 :default 9) (a i64) (b i64)])"]
APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.var" :use [Var var-static])
(defstruct P [(a i64) (b i64)])
(def p (var-static P (P :a 1 :b 2)))
""" + "".join(f"(defn f{i} [(p (ptr P))] (-> i64) (+ {i} (.a p)))\n" for i in range(USERS)) + """
(defn called [(p (ptr P))] (-> i64) (+ 0 (.a p)))
(defn generic [T] [(x T) (p (ptr P))] (-> i64) (+ 0 (.a p)))
(defn version [] (-> i64) 1)
(defn in-between [(p (ptr P))] (-> i64) (.b p))
(def torn (var-static i64 0))
(def turns (var-static i64 0))
; what a region of the program's own does: it reads the version, calls a function
; that may be left to be compiled, and reads the version again
(defn turn [] (-> i64)
  (let [before (version)
        _ (in-between (.cell p))
        after (version)]
    (primitive/store! (.cell turns) (+ (primitive/load (.cell turns)) 1))
    (when (!= before after) (primitive/store! (.cell torn) (+ (primitive/load (.cell torn)) 1)) 0)
    0))
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (live/steady (turn))
    (match (time/Duration::millis 1) (Ok [d] (time/sleep d)) (Err [_] 0)))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[:900]!r}", flush=True)
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        built = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"], cwd=work, env=env,
                               capture_output=True, text=True, timeout=900)
        if built.returncode != 0:
            print(f"FAIL the program builds\n{built.stdout}{built.stderr}")
            return 1
        with (work / "stderr.txt").open("w") as errors:
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=errors)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            port = int(port_file.read_text())
            client = nrepl.Client(port, timeout=180)

            def value(code: str, c=None) -> str:
                r = (c or client).eval(code, ns="app")
                return r.get("value") or "ERR " + r.get("err", "")

            def together(requests, seconds: float = 180):
                """What each of REQUESTS is answered, sent at once on a connection of their own."""
                c = nrepl.Client(port, timeout=seconds)
                ids = [c.send(op="eval", code=r, ns="app") for r in requests]
                done = {}
                while len(done) < len(ids):
                    m = c.receive()
                    if "status" in m:
                        done[m["id"]] = m
                c.close() if hasattr(c, "close") else None
                return [done[i].get("value") or "ERR " + str(done[i].get("err") or done[i]) for i in ids]

            layout = 0
            for name, call, text in [("a function", "(called (.cell p))", "(defn called [(p (ptr P))] (-> i64) (+ {} (.a p)))"),
                                     ("a generic function", "(generic 1.5 (.cell p))",
                                      "(defn generic [T] [(x T) (p (ptr P))] (-> i64) (+ {} (.a p)))")]:
                now, wrong, refused = 0, [], []
                for t in range(8):
                    layout += 1
                    said = together([LAYOUTS[layout % 2], call, text.format(now + 1000)])
                    if said[1] != str(now + 1):
                        wrong.append((t, said[1], now + 1))
                    if "changed P" not in said[0] or "redefined" not in said[2]:
                        refused.append(said)
                    now += 1000
                check(f"a call of {name} just after the struct's edit is answered as of when it was sent", not wrong, wrong)
                check(f"and the edits around it land ({name})", not refused, refused)

            # a region of the program's own
            for t in range(8):
                layout += 1
                together([LAYOUTS[layout % 2], f"(defn version [] (-> i64) {t + 2})"])
            check("the program's own region never saw two versions of a function", value("(primitive/load (.cell torn))") == "0",
                  value("(primitive/load (.cell torn))"))
            check("and it has the last", value("(version)") == "9", value("(version)"))

            # all at once
            before = int(value("(primitive/load (.cell turns))"))
            answers, errors = [], []

            def run(k: int) -> None:
                try:
                    for t in range(6):
                        if k == 0:
                            requests = [LAYOUTS[(layout + t + 1) % 2], "(called (.cell p))"]
                        elif k == 1:
                            requests = [f"(defn version [] (-> i64) {100 + t})", "(f3 (.cell p))", "(in-between (.cell p))"]
                        else:
                            requests = ["(do (turn) (f5 (.cell p)))", "(generic 1.5 (.cell p))", "(f7 (.cell p))"]
                        answers.extend((r, a) for r, a in zip(requests, together(requests)))
                except Exception as error:  # noqa: BLE001
                    errors.append((k, repr(error)))

            threads = [threading.Thread(target=run, args=(k,), daemon=True) for k in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(400)
            check("edits and calls from four connections at once are all answered",
                  not errors and not any(thread.is_alive() for thread in threads), errors)
            wrong = [(r, a) for r, a in answers if a.startswith("ERR")
                     or (r == "(f3 (.cell p))" and a != "4") or (r == "(f7 (.cell p))" and a != "8")
                     or (r == "(in-between (.cell p))" and a != "2") or (r == "(do (turn) (f5 (.cell p)))" and a != "6")]
            check("each as it should be", not wrong, wrong)
            check("with no region that saw two versions", value("(primitive/load (.cell torn))") == "0",
                  value("(primitive/load (.cell torn))"))
            time.sleep(0.5)
            check("and the program goes on", int(value("(primitive/load (.cell turns))")) > before,
                  (before, value("(primitive/load (.cell turns))")))
        finally:
            program.kill()
            program.wait()
    print(f"call order: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
