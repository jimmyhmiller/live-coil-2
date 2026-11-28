#!/usr/bin/env python3
"""`live`, the command an agent's hooks run, against a running program.

    tests/running/cli.py                   (compiler from $COIL, else `coil`)

`tools/live` is built, and a live program with two files runs. Each check runs
`live` as Claude Code runs a hook (its input JSON on standard input) or as a
person runs it, after editing the program's files on disk:

- an Edit the program takes is said, as context for the agent;
- an Edit that does not compile is a problem the agent is told to act on,
  with Coil's diagnostic at the file and line;
- an Edit that leaves a function of another file paused says so;
- an Edit of a file that is not Coil says nothing;
- an Edit of a .coil file the program does not run says so, and asks nothing;
- an Edit that adds an import says the program took it;
- an Edit of `main`, a `defn*`, says the program keeps the one it has until
  it restarts, and asks nothing; but until then the program lacks what its
  files say: `live sync` exits 1, and a turn's end says so once;
- a change of spacing or comments only is no change;
- an Edit that needs a migration says what to write, and writing the
  migration file lands both;
- `live sync` exits 1 while something waits, 0 once everything landed;
- `live eval` answers with the program's value;
- a definition sent with `eval` that no file says is drift: an Edit still
  passes, but a turn cannot end until a file says it;
- `live hold` holds the files: an Edit is checked and said, with a caller it
  would pause, nothing lands and nothing pauses; a turn cannot end while the
  held change would not land whole, and once it would, the end of the turn
  lands it all as one edit;
- a session that starts is told the program is live;
- a turn cannot end while the program lacks what its files say, unless it is
  already being kept going for that;
- once the program has stopped, an Edit says the program is not running.

Exit 0 when every check holds.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

COIL = os.environ.get("COIL") or shutil.which("coil")

LIB = """(module lib)
(import "live")

(defn scale [(x i64)] (-> i64) (* x 2))
"""

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "lib" :use [scale])
(import "coil.var" :use [Var var-static])

(defstruct Box [(w i64) (h i64)])

(def the-box (var-static Box (Box :w 2 :h 3)))

(defn a [] (-> i64) 1)

(defn b [] (-> i64) (scale 3))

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
            print(f"     got {seen!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        live = work / "live-bin"
        tool = subprocess.run([COIL, "build", "-o", str(live)], cwd=ROOT / "tools" / "live",
                              capture_output=True, text=True)
        if tool.returncode != 0:
            print(f"FAIL live builds\n{tool.stdout}{tool.stderr}")
            return 1
        app, lib = work / "app.coil", work / "lib.coil"
        app.write_text(APP)
        lib.write_text(LIB)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def run(*arguments: str, stdin: str = "") -> subprocess.CompletedProcess:
            return subprocess.run([str(live), *arguments], cwd=work, input=stdin,
                                  capture_output=True, text=True, timeout=120)

        def hook(command: str, payload: dict) -> dict | None:
            done = run(command, stdin=json.dumps(payload))
            out = done.stdout.strip()
            if done.returncode != 0:
                return {"exit": done.returncode, "stderr": done.stderr}
            return json.loads(out) if out else None

        def edited(path: Path) -> dict:
            return {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(work),
                    "tool_input": {"file_path": str(path), "old_string": "", "new_string": ""}}

        def edit(path: Path, old: str, new: str) -> None:
            text = path.read_text()
            assert old in text, old
            path.write_text(text.replace(old, new))

        try:
            for _ in range(200):
                if (work / ".nrepl-port").exists() and (work / ".nrepl-port").read_text().strip():
                    break
                time.sleep(0.05)

            edit(app, "(defn a [] (-> i64) 1)", "(defn a [] (-> i64) 10)")
            out = hook("hook", edited(app))
            context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            check("an Edit the program takes is said, as context for the agent",
                  "decision" not in (out or {}) and "(redefined a)" in context, out)

            edit(app, "(defn a [] (-> i64) 10)", "(defn a [] (-> i64)\n  (+ 10 true))")
            out = hook("hook", edited(app))
            reason = (out or {}).get("reason", "")
            check("an Edit that does not compile is a problem the agent acts on",
                  (out or {}).get("decision") == "block" and "does not compile" in reason, out)
            line = app.read_text().splitlines().index("  (+ 10 true))") + 1
            check("with Coil's diagnostic at the file and line",
                  "error: in 'app.a'" in reason and f"app.coil:{line}:9" in reason, reason)

            check("live sync exits 1 while something waits", run("sync").returncode == 1,
                  run("sync").stdout)
            out = hook("stop-hook", {"hook_event_name": "Stop", "cwd": str(work), "stop_hook_active": False})
            check("a turn cannot end while the program lacks what its files say",
                  (out or {}).get("decision") == "block" and "app.coil" in (out or {}).get("reason", ""), out)
            out = hook("stop-hook", {"hook_event_name": "Stop", "cwd": str(work), "stop_hook_active": True})
            check("unless it is already being kept going for that", out is None, out)

            edit(app, "(+ 10 true)", "(+ 10 0)")
            done = run("sync")
            check("live sync exits 0 once everything landed", done.returncode == 0, done.stdout)
            done = run("eval", "(a)", "app")
            check("live eval answers with the program's value", done.stdout.strip() == "10", done)

            edit(lib, "(defn scale [(x i64)] (-> i64) (* x 2))",
                 "(defn scale [(x i64) (by i64)] (-> i64) (* x by))")
            out = hook("hook", edited(lib))
            reason = (out or {}).get("reason", "")
            check("an Edit that leaves a function of another file paused says so",
                  (out or {}).get("decision") == "block" and "`b`" in reason and "PAUSED" in reason, out)
            edit(app, "(defn b [] (-> i64) (scale 3))", "(defn b [] (-> i64) (scale 3 5))")
            out = hook("hook", edited(app))
            check("and fixing it there is taken", "decision" not in (out or {}), out)
            check("so the program runs again", run("eval", "(b)", "app").stdout.strip() == "15",
                  run("eval", "(b)", "app"))

            edit(app, "(defstruct Box [(w i64) (h i64)])", "(defstruct Box [(w i64) (h i64) (area i64)])")
            edit(app, "(Box :w 2 :h 3)", "(Box :w 2 :h 3 :area 6)")
            out = hook("hook", edited(app))
            reason = (out or {}).get("reason", "")
            check("an Edit that needs a migration says what to write",
                  (out or {}).get("decision") == "block" and "(live/init Box area VALUE)" in reason, out)
            migration = work / ".live" / "migrations" / "001-area.coil"
            migration.parent.mkdir(parents=True)
            migration.write_text("(module app)\n(live/init Box area (* (.w old) (.h old)))\n")
            out = hook("hook", {"hook_event_name": "PostToolUse", "tool_name": "Write", "cwd": str(work),
                                "tool_input": {"file_path": str(migration), "content": ""}})
            context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            check("and writing the migration file lands both",
                  "decision" not in (out or {}) and "(changed Box)" in context and "(migrated " in context,
                  out)
            check("with the value the migration says",
                  run("eval", "(.area (.cell the-box))", "app").stdout.strip() == "6",
                  run("eval", "(.area (.cell the-box))", "app"))

            out = hook("hook", edited(work / "notes.txt"))
            check("an Edit of a file that is not Coil says nothing", out is None, out)

            stray = work / "scratch_test.coil"
            stray.write_text("(module scratch-test)\n(defn t [] (-> i64) 1)\n")
            out = hook("hook", edited(stray))
            context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            check("an Edit of a .coil file the program does not run says so, and asks nothing",
                  "decision" not in (out or {}) and "not a file of the running program" in context, out)

            edit(app, '(import "coil.var" :use [Var var-static])',
                 '(import "coil.var" :use [Var var-static])\n(import "coil.mem" :as mem)')
            out = hook("hook", edited(app))
            context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            check("an Edit that adds an import says the program took it",
                  "decision" not in (out or {}) and "(imported coil.mem)" in context, out)

            edit(app, "(time/Duration::millis 20)", "(time/Duration::millis 25)")
            out = hook("hook", edited(app))
            context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            check("an Edit of main, a defn*, says the program keeps the one it has until it restarts, and asks nothing",
                  "decision" not in (out or {}) and "`main`" in context
                  and "until it RESTARTS" in context, out)
            check("and live sync exits 1 until the program restarts", run("sync").returncode == 1,
                  run("sync").stdout)
            out = hook("stop-hook", {"hook_event_name": "Stop", "cwd": str(work), "stop_hook_active": False})
            check("a turn's end says a restart is needed",
                  (out or {}).get("decision") == "block" and "`main`" in (out or {}).get("reason", "")
                  and "RESTARTS" in (out or {}).get("reason", ""), out)
            out = hook("stop-hook", {"hook_event_name": "Stop", "cwd": str(work), "stop_hook_active": True})
            check("once", out is None, out)
            edit(app, "(time/Duration::millis 25)", "(time/Duration::millis 20)")
            check("and with main as the program has it, nothing waits", run("sync").returncode == 0,
                  run("sync").stdout)
            edit(app, "(defn a [] (-> i64)\n  (+ 10 0))", "(defn a []   (-> i64) ; spaced out\n\n  (+  10\n     0))")
            done = run("sync")
            check("a change of spacing or comments only is no change",
                  done.returncode == 0 and "redefined" not in done.stdout, done.stdout)
            edit(app, "(defn a []   (-> i64) ; spaced out\n\n  (+  10\n     0))", "(defn a [] (-> i64)\n  (+ 10 0))")

            done = run("eval", "(defn extra [] (-> i64) 5)", "app")
            check("a definition can be sent with eval", done.stdout.strip() == "((defined extra))", done)
            edit(app, "(defn a [] (-> i64)\n  (+ 10 0))", "(defn a [] (-> i64)\n  (+ 11 0))")
            out = hook("hook", edited(app))
            context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            check("an Edit still passes, and says what runs that no file says",
                  "decision" not in (out or {}) and "(redefined a)" in context
                  and "no file says them" in context and "extra" in context, out)
            check("live sync exits 1 while something runs that no file says",
                  run("sync").returncode == 1, run("sync").stdout)
            out = hook("stop-hook", {"hook_event_name": "Stop", "cwd": str(work), "stop_hook_active": False})
            check("a turn cannot end while something runs that no file says",
                  (out or {}).get("decision") == "block" and "extra" in (out or {}).get("reason", ""), out)
            edit(app, "(defn a [] (-> i64)\n  (+ 11 0))",
                 "(defn a [] (-> i64)\n  (+ 11 0))\n\n(defn extra [] (-> i64) 5)")
            out = hook("hook", edited(app))
            context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            check("once a file says it, it is not drift",
                  "no file says them" not in context and run("sync").returncode == 0, (out, run("sync").stdout))

            done = run("hold")
            check("live hold holds the files", done.returncode == 0 and "HELD" in done.stdout, done)
            edit(lib, "(defn scale [(x i64) (by i64)] (-> i64) (* x by))",
                 "(defn scale [(x i64) (by i64) (plus i64)] (-> i64) (+ plus (* x by)))")
            out = hook("hook", edited(lib))
            context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
            said = context + (out or {}).get("reason", "")
            check("a held Edit is checked and said, with the caller it would pause, and nothing pauses",
                  "HELD" in said and "`scale`" in said and "b would have to pause" in said
                  and "would not land yet" in said and "PAUSED" not in said, out)
            check("the program runs what it ran", run("eval", "(b)", "app").stdout.strip() == "15",
                  run("eval", "(b)", "app"))
            out = hook("stop-hook", {"hook_event_name": "Stop", "cwd": str(work), "stop_hook_active": False})
            check("a turn cannot end with a held change that would not land whole: none of it lands",
                  (out or {}).get("decision") == "block" and "b would have to pause" in (out or {}).get("reason", "")
                  and run("eval", "(b)", "app").stdout.strip() == "15" and "HELD" in run("sync").stdout,
                  (out, run("eval", "(b)", "app").stdout))
            edit(app, "(defn b [] (-> i64) (scale 3 5))", "(defn b [] (-> i64) (scale 3 5 1))")
            hook("hook", edited(app))
            out = hook("stop-hook", {"hook_event_name": "Stop", "cwd": str(work), "stop_hook_active": False})
            check("the end of a turn lands what was held, as one edit", out is None, out)
            check("and the program runs it", run("eval", "(b)", "app").stdout.strip() == "16",
                  run("eval", "(b)", "app"))
            check("and the files are not held any more", "HELD" not in run("sync").stdout, run("sync").stdout)

            done = run("session-start", stdin=json.dumps({"hook_event_name": "SessionStart",
                                                           "cwd": str(work)}))
            check("a session that starts is told the program is live",
                  "RUNNING live Coil program" in done.stdout and done.returncode == 0, done.stdout)
        finally:
            program.kill()
            program.wait()

        out = hook("hook", edited(app))
        context = (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
        check("once the program has stopped, an Edit says it is not running",
              "not running" in context, out)

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
