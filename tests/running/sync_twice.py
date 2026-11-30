#!/usr/bin/env python3
"""What a file writes twice, through `sync` (research round 38):

- a name defined twice, or an impl of one trait for one type written twice,
  is not sent: sync says why at the second (`pending`), and the program keeps
  what it has; taken out again, the file is as the program has it;
- a type's methods written in several inherent impls are one impl to the
  program: a save that changes one of them changes what changed, and the
  others stay; a method written twice in them is refused, at the second.

    tests/running/sync_twice.py         (compiler from $COIL, else `coil`)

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
(import "coil.var" :use [Var var-static])
(defstruct Dog [(age i64)])
(deftrait Speak [Self] (speak [(self (ptr Self))] (-> i64)))
(def dog (var-static Dog (Dog :age 3)))
(impl Speak Dog (speak [(self (ptr Dog))] (-> i64) (.age self)))
(impl Dog (bark [(d (ptr Dog))] (-> i64) 5))
(impl Dog (wag [(d (ptr Dog))] (-> i64) 6))
(defn uses-bark [] (-> i64) (Dog::bark (.cell dog)))
(defn uses-wag [] (-> i64) (Dog::wag (.cell dog)))
(defn uses-speak [] (-> i64) (Speak::speak (.cell dog)))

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

            SPEAK = "(impl Speak Dog (speak [(self (ptr Dog))] (-> i64) (.age self)))"
            TWICE_SPEAK = "(impl Speak Dog (speak [(self (ptr Dog))] (-> i64) 777))"
            WAG = "(impl Dog (wag [(d (ptr Dog))] (-> i64) 6))"
            TWICE_BARK = "(impl Dog (bark [(d (ptr Dog))] (-> i64) 55))"
            USES = "(defn uses-bark [] (-> i64) (Dog::bark (.cell dog)))"
            TWICE_USES = "(defn uses-bark [] (-> i64) 999)"

            def values() -> str:
                return " ".join(value(e) for e in ("(uses-bark)", "(uses-wag)", "(uses-speak)"))

            check("the program runs both impls of Dog", values() == "5 6 3", values())

            edit(SPEAK, SPEAK + "\n" + TWICE_SPEAK)
            said = sync()
            check("an impl of Speak for Dog written twice is not sent, and sync says why at the second",
                  said.startswith("((pending ") and '"impl Speak Dog"' in said and "written twice in this file" in said
                  and "(redefined" not in said, said)
            check("the program keeps what it has", values() == "5 6 3", values())
            check("sync again says the same", "written twice in this file" in sync(), sync())
            edit("\n" + TWICE_SPEAK, "")
            check("taken out, the file is as the program has it", sync() == "()", sync())

            edit(USES, USES + "\n" + TWICE_USES)
            said = sync()
            check("a function defined twice is not sent", '"uses-bark"' in said and "written twice in this file" in said,
                  said)
            check("and the program keeps it", values() == "5 6 3", values())
            edit("\n" + TWICE_USES, "")
            check("taken out, nothing is sent", sync() == "()", sync())

            edit(WAG, WAG + "\n" + TWICE_BARK)
            said = sync()
            check("a method written twice in Dog's impls is refused at the second",
                  "`bark` is a method of `Dog` written twice" in said and "(deleted" not in said, said)
            check("and the program keeps both impls", values() == "5 6 3", values())
            edit("\n" + TWICE_BARK, "")
            check("taken out, nothing is sent", sync() == "()", sync())

            # written above the program's copy: the program keeps its own
            # wherever the file puts the other (research round 39)
            edit(USES, TWICE_USES + "\n" + USES)
            said = sync()
            check("a copy written above the program's is not sent", "written twice in this file" in said
                  and "(redefined" not in said, said)
            check("and the program keeps its own", values() == "5 6 3", values())
            edit(TWICE_USES + "\n", "")
            check("taken out, nothing is sent", sync() == "()", sync())
            check("and the program still has it", values() == "5 6 3", values())
            edit(SPEAK, TWICE_SPEAK + "\n" + SPEAK)
            said = sync()
            check("an impl written above the program's is not sent", "written twice in this file" in said
                  and "(redefined" not in said and values() == "5 6 3", said)
            edit(TWICE_SPEAK + "\n", "")
            check("taken out, nothing is sent", sync() == "()" and values() == "5 6 3", sync())
            edit("(impl Dog (bark", TWICE_BARK + "\n(impl Dog (bark")
            said = sync()
            check("a method written above, in another impl of its type, is not sent",
                  "`bark` is a method of `Dog` written twice" in said and "(deleted" not in said and values() == "5 6 3", said)
            edit(TWICE_BARK + "\n", "")
            check("taken out, nothing is sent", sync() == "()" and values() == "5 6 3", sync())

            edit("(-> i64) 5))", "(-> i64) 50))")
            said = sync()
            check("a save that changes one of Dog's impls changes that method", said == "((redefined bark))", said)
            check("and the other impl stays", values() == "50 6 3", values())
            edit("(-> i64) 6))", "(-> i64) 60))")
            said = sync()
            check("and the other way round", said == "((redefined wag))", said)
            check("each holds what the file says", values() == "50 60 3", values())
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"sync twice: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
