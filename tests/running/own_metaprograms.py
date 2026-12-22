#!/usr/bin/env python3
"""A program with a checker or a transform of its own, in a module of it or in one its
manifest names, is edited as any other, and its checker sees what an edit sends
(research round 72, c8n9vaa96rj). Such a module was left out of what live makes live:
in the entry module the live build was refused, and in another nothing of it could be
changed.

    tests/running/own_metaprograms.py     (compiler from $COIL, else `coil`)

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

MANIFEST = f"""[package]
name = "own"
entry = "src/app.coil"

[dependencies]
live = {{ path = "{ROOT}" }}
USE
[profile.live]
inherits = "debug"
use = ["live", "live.nrepl"]
"""

RULES = """(defn word? [(f Code) (w (slice u8))] (-> bool)
  (cond (not (primitive/code-sym? f)) false (= (primitive/code-source f) w) true :else false))
(defn times [(f Code) (w (slice u8))] (-> i64)
  (if (primitive/code-list? f)
      (let [(mut n) 0] (for [i (range 0 (primitive/code-count f))] (set! n (+ n (times (primitive/code-nth f i) w)))) n)
      (if (word? f w) 1 0)))
(defn limit [] (-> i64) (cond (> 2 1) 0 :else 1))
(defn rules [(modules Code)] (-> Code)
  (let [forms (meta/user-forms modules)]
    (for [i (range 0 (primitive/code-count forms))]
      (when (> (times (primitive/code-nth forms i) "forbidden") (limit))
        (primitive/report (primitive/code-nth forms i) "house: forbidden") 0))
    modules))
"""
# a checker answers nothing, and a transform the program
CHECKER = RULES + "(defn checked [(modules Code)] (-> void) (do (rules modules) (do)))\n(meta/register-checker checked)\n"
SAME = "(import \"coil.meta\" :as meta)\n(defn same [(m Code)] (-> Code) m)\n(meta/register-transform same)\n"
IMPORTS = '(import "coil.primitive" :as primitive)\n(import "coil.meta" :as meta)\n'
OWN = """(defstruct P [(x i64)])
(def g (var-static P (P :x 3)))
(defn f [] (-> i64) 1)
(defn h [] (-> i64) (+ (f) (.x (.cell g))))
"""

# what it is; the manifest's `use`; what is in app.coil, app/parts.coil and house/rules.coil
CASES = [
    ("a checker the manifest names", '[metaprograms]\nuse = ["house.rules"]\n', OWN, "", IMPORTS + CHECKER, True),
    ("a transform the manifest names", '[metaprograms]\nuse = ["house.rules"]\n', OWN, "", IMPORTS + RULES + "(meta/register-transform rules)\n", True),
    ("a transform in the entry module", "", SAME + OWN, "", "", False),
    ("a transform in another module", "", "", SAME + OWN, "", False),
    ("a checker in another module", "", "", IMPORTS + CHECKER + OWN, "", True),
]


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[-1200:]!r}", flush=True)
            failures.append(what)

    for name, use, app, parts, rules, checks in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "src/house").mkdir(parents=True)
            (work / "src/app").mkdir()
            (work / "Coil.toml").write_text(MANIFEST.replace("USE", use))
            ns = "app.parts" if parts else "app"
            (work / "src/app.coil").write_text(
                '(module app)\n(import "live.api" :as live)\n(import "coil.time" :as time)\n(import "coil.var" :use *)\n'
                + ('(import "app.parts" :as parts)\n' if parts else "") + app
                + f"(defn step [] (-> i64) ({'parts/h' if parts else 'h'}))\n"
                + "(defn* main [] (-> i64) (loop (live/steady (step)) (match (time/Duration::millis 10) (Ok [d] (time/sleep d)) (Err [_] 0))) 0)\n")
            if parts:
                (work / "src/app/parts.coil").write_text('(module app.parts)\n(import "coil.var" :use *)\n' + parts)
            if rules:
                (work / "src/house/rules.coil").write_text("(module house.rules)\n" + rules)
            env = dict(os.environ, LIVE_WATCH="0")
            build = subprocess.run([COIL, "build", "--profile", "live", "-o", "app.bin", "--emit-state", "app.state"], cwd=work,
                                   env=dict(env, LIVE_STATE=str(work / "app.state")), capture_output=True, text=True, timeout=900)
            check(f"{name}: it builds live", build.returncode == 0, build.stdout + build.stderr)
            if build.returncode:
                continue
            if checks:
                # and what a build has: a live function is its author's still, and is said once
                home = work / ("src/app/parts.coil" if parts else "src/app.coil")
                right = home.read_text()
                home.write_text(right + "(defn wrong [] (-> i64) (let [forbidden 1] forbidden))\n")
                refused = subprocess.run([COIL, "build", "--profile", "live", "-o", "wrong.bin", "--emit-state", "wrong.state"], cwd=work,
                                         env=dict(env, LIVE_STATE=str(work / "wrong.state")), capture_output=True, text=True, timeout=900)
                home.write_text(right)
                said = refused.stdout + refused.stderr
                check(f"{name}: what a live build has is checked", refused.returncode != 0 and said.count("house: forbidden") == 1, said)
            program = subprocess.Popen([str(work / "app.bin")], cwd=work, env=dict(env, LIVE_STATE=str(work / "app.state")),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=60)

                def value(code: str, to: str = ns) -> str:
                    r = client.eval(code, ns=to)
                    return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

                check(f"{name}: it runs", value("(h)") == "4", value("(h)"))
                said = value("(defn f [] (-> i64) 2)")
                check(f"{name}: a function is edited", "(redefined f)" in said and value("(h)") == "5", said)
                said = value("(defstruct P [(x i64) (y i64 :default 5)])")
                check(f"{name}: a struct is laid out anew", "(changed P)" in said and value("(h)") == "5", said)
                if checks:
                    said = value("(defn bad [] (-> i64) (let [forbidden 1] forbidden))")
                    check(f"{name}: what an edit sends is checked", "house: forbidden" in said, said)
                said = value("(defn f [] (-> i64) 3)")
                check(f"{name}: and an edit after it lands", "(redefined f)" in said and value("(step)", "app") == "6", said)
                client.close()
            finally:
                program.kill()
                program.wait()
    print(f"own metaprograms: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
