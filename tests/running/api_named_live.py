#!/usr/bin/env python3
"""A program written with `live.api`, named `live` in it as project.md says, is edited as
any other (research round 72). What live writes into a module named its own macros by
`live`, which there is `live.api`: a program with an impl of a trait was refused as it
was built live. It also declares an extern twice, as it is, which Coil takes as one.

    tests/running/api_named_live.py        (compiler from $COIL, else `coil`)

Exit 0 when every check holds.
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

MANIFEST = f"""[package]
name = "devonly"
entry = "src/app.coil"

[dependencies]
live = {{ path = "{ROOT}" }}

[profile.live]
inherits = "debug"
use = ["live", "live.nrepl"]
"""

SHAPES = """(module app.shapes)
(import "live.api" :as live)
(import "coil.cc" :as cc)
(extern labs :cc (cc/NativeCc::C) [i64] (-> i64))
(export Shape area Sq twice)
(deftrait Shape [Self] (area [(self (ptr Self))] (-> i64)))
(defstruct Sq [(side i64)])
(impl Shape Sq (area [(self (ptr Sq))] (-> i64) (* (.side self) (.side self))))
(defn twice [(n i64)] (-> i64) (labs (* -2 n)))
(extern labs :cc (cc/NativeCc::C) [i64] (-> i64))
"""

APP = """(module app)
(import "live.api" :as live)
(import "app.shapes" :as shapes)
(import "coil.io" :use *)
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.var" :use *)

(defstruct Rect [(w i64) (h i64)])
(impl shapes/Shape Rect (area [(self (ptr Rect))] (-> i64) (* (.w self) (.h self))))
(def rect (var-static Rect (Rect :w 3 :h 4)))
(def held (Var :cell (primitive/alloc-static (dyn shapes/Shape))))
(defn hold! [] (-> i64) (primitive/store! (.cell held) (primitive/make-dyn shapes/Shape (.cell rect))) 0)
(defn held-area [] (-> i64) (shapes/area (primitive/load (.cell held))))
(defn pick [T] [(x T)] (-> T) x)
(const K 5)
(defn step [] (-> i64) (+ K (shapes/twice 4)))

(defn* main [] (-> i64)
  (hold!)
  (loop
    (live/steady (step))
    (live/blocking (match (time/Duration::millis 5) (Ok [d] (time/sleep d)) (Err [_] 0))))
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
        work = Path(tmp).resolve()
        (work / "src/app").mkdir(parents=True)
        (work / "Coil.toml").write_text(MANIFEST)
        app, shapes = work / "src/app.coil", work / "src/app/shapes.coil"
        app.write_text(APP)
        shapes.write_text(SHAPES)
        env = dict(os.environ, LIVE_WATCH="0")
        plain = subprocess.run([COIL, "build", "-o", "plain"], cwd=work, env=env, capture_output=True, text=True)
        check("the program builds plainly", plain.returncode == 0, plain.stdout + plain.stderr)
        live = subprocess.run([COIL, "build", "--profile", "live", "-o", "live", "--emit-state", "live.state"],
                              cwd=work, env=env, capture_output=True, text=True)
        check("and live, with the profile", live.returncode == 0, live.stdout + live.stderr)
        if live.returncode != 0:
            print(f"api named live: {len(failures)} failed")
            return 1
        program = subprocess.Popen([str(work / "live")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port_file.read_text().strip()), timeout=60)

            def value(code: str, ns: str = "app") -> str:
                r = client.eval(code, ns=ns)
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def sync() -> str:
                r = client.request(op="sync")
                return r.get("value", repr(r))

            check("expressions run", (value("(step)"), value("(held-area)")) == ("13", "12"), (value("(step)"), value("(held-area)")))
            check("nothing is to be saved", sync() == "()", sync())
            said = value("(defstruct Rect [(w i64) (h i64) (z i64 :default 1)])")
            check("a struct a trait object holds is laid out anew", "(changed Rect)" in said and value("(held-area)") == "12",
                  (said, value("(held-area)")))
            said = value("(impl shapes/Shape Rect (area [(self (ptr Rect))] (-> i64) (+ (.z self) (* (.w self) (.h self)))))")
            check("an impl of another module's trait is given again", "ERR" not in said and value("(held-area)") == "13",
                  (said, value("(held-area)")))
            said = value("(defstruct Rect [(w i64) (h i64) (z i64 :default 1) (q i64 :default 0)])\n(live/init Rect q (+ 100 (.w old)))")
            check("live's own forms are named as they are anywhere", "(changed Rect)" in said and value("(.q (.cell rect))") == "103",
                  (said, value("(.q (.cell rect))")))
            said = value("(const K 7)")
            check("a constant", "(redefined K)" in said and value("(step)") == "15", said)
            said = value("(impl Shape Sq (area [(self (ptr Sq))] (-> i64) (.side self)))", "app.shapes")
            check("an impl in the trait's module", "ERR" not in said, said)
            said = value("(defn* called [] (-> i64) (live/steady 3))")
            check("live.api's own are named by it still", "ERR" not in said and value("(called)") == "3", (said, value("(called)")))

            # the extern is declared twice: once, twice again, and changed
            text = SHAPES.replace("(area [(self (ptr Sq))] (-> i64) (* (.side self) (.side self)))", "(area [(self (ptr Sq))] (-> i64) (.side self))")
            EXTERN = "(extern labs :cc (cc/NativeCc::C) [i64] (-> i64))\n"
            shapes.write_text(text.replace("(* -2 n)", "(* -3 n)"))
            app.write_text(APP.replace("(const K 5)", "(const K 7)"))
            said = sync()
            check("a save of a function that calls an extern declared twice", "(redefined twice)" in said and "labs" not in said
                  and value("(shapes/twice 4)") == "12", said)
            for what, now in (("once", text[:text.rindex(EXTERN)]), ("twice again", text), ("three times", text + EXTERN), ("once, the last", text.replace(EXTERN, "", 1))):
                shapes.write_text(now.replace("(* -2 n)", "(* -3 n)"))
                said = sync()
                check(f"the extern declared {what}: nothing is to be done", "labs" not in said, said)
            abs2 = "(extern abs :cc (cc/NativeCc::C) [i32] (-> i32))\n"
            shapes.write_text(text.replace("(* -2 n)", "(* -3 n)") + abs2 + abs2 + "(defn pos [(n i32)] (-> i32) (abs n))\n")
            said = sync()
            check("a new extern declared twice lands once", said.count("(defined abs)") == 1 and "(defined pos)" in said
                  and value("(pos (: -3 i32))", "app.shapes") == "3", said)
            again = sync()
            check("and the next save has nothing of it to do", "abs" not in again and "pos" not in again, again)
            check("the program goes on", program.poll() is None, program.poll())
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"api named live: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
