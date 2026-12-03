#!/usr/bin/env python3
"""What a file no longer defines is deleted by `sync` (research round 34):

- a global or a constant the file no longer has is deleted, and a function
  that reads it is paused, as one that calls a deleted function is; put back,
  the global holds what the file says, and the function goes on;
- one the program cannot delete, as a global was made from it, stays, and
  `sync` says so (`pending-delete`), with why;
- a definition an eval deletes that the file still has is sent again by the
  next `sync`, and what it paused goes on; an expression that calls it
  meanwhile is told the compiler's error;
- one an eval gave the program is drift only while the program has it: not
  once a sync or an eval deletes it (research round 52);
- one the program keeps, as no edit takes it away, is said to be kept by the
  form the file no longer has, whatever else the save changes (round 59).
- one an eval changed, saved as it is in a save that is rejected, is drift again
  once the file is put back: the program did not take it from the file (round 63).

    tests/running/sync_deletes.py         (compiler from $COIL, else `coil`)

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

(def counter (var-static i64 41))
(const K 7)
(const M 3)
(def sized (var-static i64 M))
(defn helper [] (-> i64) 10)
(defn uses-helper [] (-> i64) (+ (helper) 1))
(defn uses-counter [] (-> i64) (primitive/load (.cell counter)))
(defn uses-k [] (-> i64) (* K 2))

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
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
            print(f"     got {str(seen)[-1500:]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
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
            port_file = work / ".nrepl-port"
            for _ in range(200):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port_file.read_text().strip()), timeout=60)

            def sync() -> str:
                reply = client.request(op="sync")
                return reply.get("value", repr(reply))

            def value(expr: str) -> str:
                r = client.eval(expr, ns="app")
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def edit(old: str, new: str) -> None:
                text = app.read_text()
                assert old in text, old
                app.write_text(text.replace(old, new))

            check("the program has its globals", value("(uses-counter)") == "41", value("(uses-counter)"))

            edit("(def counter (var-static i64 41))\n", "")
            said = sync()
            check("a global the file no longer has is deleted, pausing what reads it",
                  "(deleted counter)" in said and "(paused uses-counter" in said, said)
            edit("(const K 7)\n", "(const K 7)\n(def counter (var-static i64 5))\n")
            said = sync()
            check("put back, it is defined, and what it paused is compiled again",
                  "(defined counter)" in said and "(recompiled uses-counter)" in said, said)
            check("holding what the file says", value("(uses-counter)") == "5", value("(uses-counter)"))

            edit("(const K 7)\n", "")
            said = sync()
            check("a constant the file no longer has is deleted, pausing what reads it",
                  "(deleted K)" in said and "(paused uses-k" in said, said)
            edit("(defn uses-k [] (-> i64) (* K 2))", "(defn uses-k [] (-> i64) 4)")
            check("a fix of what it paused lands", "(redefined uses-k)" in sync() and value("(uses-k)") == "4",
                  value("(uses-k)"))

            edit("(const M 3)\n", "")
            said = sync()
            check("a constant a global was made from is not deleted, and sync says why",
                  "(pending-delete " in said and '"M"' in said and "`app.sized`, a global, was made from `M`" in said,
                  said)
            check("the program keeps it", value("(+ M 0)") == "3", value("(+ M 0)"))
            edit("(def sized (var-static i64 M))\n", "")
            said = sync()
            check("deleted with what was made from it, it goes", "(deleted M)" in said and "(deleted sized)" in said,
                  said)

            said = value("(live/delete helper)")
            check("an eval deletes a function the file has", "(deleted helper)" in said and "(paused uses-helper" in said,
                  said)
            said = value("(helper)")
            check("an expression that calls it is told the compiler's error, not of a printer",
                  "call to undefined function 'helper'" in said and "printer" not in said, said)
            check("once, and naming no function live made of the expression (research round 36)",
                  said.count("call to undefined function 'helper'") == 1 and "live--expression" not in said, said)
            check("at its line in what was sent (research round 37)", "<jit>:1:1" in said, said)
            said = sync()
            check("the next sync sends it again, and what it paused goes on",
                  "(defined helper)" in said and "(recompiled uses-helper)" in said, said)
            check("and it runs", value("(uses-helper)") == "11", value("(uses-helper)"))
            check("a sync after it sends nothing", sync() == "()", sync())

            def status() -> str:
                return (work / ".live" / "status").read_text()

            said = value("(defn uses-k [] (-> i64) 5)")
            check("an eval defines a file's function again", "(redefined uses-k)" in said, said)
            check("which is drift", sync() == '((drift "app" "uses-k"))', sync())
            edit("(defn uses-k [] (-> i64) 4)\n", "")
            said = sync()
            check("deleted from the file, it is deleted and no drift", said == "((deleted uses-k))", said)
            check("nor is it in the status", "(drift" not in status(), status())
            check("nor does the next sync say it is", sync() == "()", sync())
            said = value("(defn extra [] (-> i64) 5)\n(defn extra2 [] (-> i64) 6)")
            check("an eval defines two functions no file has", "(defined extra)" in said and "(defined extra2)" in said, said)
            said = value("(live/delete extra)")
            check("an eval deletes one of them", "(deleted extra)" in said, said)
            check("the status says at once that only the other is drift",
                  '(drift "app" "extra2")' in status() and '"extra")' not in status(), status())
            check("and so does a sync", sync() == '((drift "app" "extra2"))', sync())
            # a global made from it keeps the program's constant: it has it still
            said = value("(const N 8)\n(def made (var-static i64 N))")
            check("an eval defines a constant and a global made from it", "(defined N)" in said, said)
            said = value("(live/delete N)")
            check("a delete that is refused leaves it drift",
                  "(deleted N)" not in said and '(drift "app" "N")' in sync(), (said, sync()))

            whole = app.read_text()
            said = value("(defn uses-helper [] (-> i64) 77)")
            check("an eval changes a function", "(redefined uses-helper)" in said, said)
            app.write_text(whole.replace("(defn uses-helper [] (-> i64) (+ (helper) 1))", "(defn uses-helper [] (-> i64) 77)")
                           .replace("(defn helper [] (-> i64) 10)", "(defn helper [] (-> i64) 10)\n(deftrait T [Self] (t [(s (ptr Self))] (-> i64)))\n(impl T Nowhere (t [(s (ptr Nowhere))] (-> i64) 1))"))
            rejected = sync()
            check("saved as it is, with what does not land", "(rejected " in rejected or "(pending " in rejected, rejected)
            app.write_text(whole)
            said = sync()
            check("and put back, it is sent again, or is drift",
                  value("(uses-helper)") == "11" or '(drift "app" "uses-helper")' in said,
                  (said, value("(uses-helper)")))
            value("(defn uses-helper [] (-> i64) (+ (helper) 1))")
            sync()

            # the form that is gone is the file's last; what lands moves what is
            # kept of the others
            text = app.read_text()
            at = text.index("(defn* main")
            kept = text[at:].strip()
            app.write_text(text[:at])
            said = sync()
            check("main taken out of the file is kept", said.count("(kept ") == 1 and "(defn* main" in said, said)
            app.write_text(text[:at].replace("(defn helper [] (-> i64) 10)", "(defn helper [] (-> i64) 20)"))
            said = sync()
            check("and is what is said to be kept as another form lands",
                  "(redefined helper)" in said and said.count("(kept ") == 1 and "(defn* main" in said.split("(kept ")[1], said)
            check("in the status too", "(kept " in status() and "(defn* main" in status().split("(kept ")[1], status())
            app.write_text(text[:at].replace("(defn helper [] (-> i64) 10)", "(defn helper [] (-> i64) 20)") + kept + "\n")
            check("put back, nothing is kept", "(kept " not in sync(), sync())
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"sync deletes: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
