#!/usr/bin/env python3
"""What live says of a save and of an eval, read the way an agent reads it.

    tests/running/reporting.py             (compiler from $COIL, else `coil`)

`tools/live` is built, and a live program with three files runs, holding a
value of a sum. Each check edits its files on disk and runs `live` as a person
or a hook does, or sends an eval over nREPL:

- a save whose sum change needs `live/becomes`, where the rest of the save
  then does not compile without it, says the form that is to blame first,
  with live's diagnostic, and the rest's diagnostic after it, saying those
  are left out; the forms that did not land with the rest are named once,
  not each with the rest's diagnostic again; and so does a held save;
- a form that names nothing, a `derive`, is named by what it is
  (`derive Eq Status`), never by nothing;
- while the files are held, a save is answered with what of that file waits
  to land, and how many forms of other files do, not with every held form of
  every file again; `live sync` lists them all, file by file, with the
  files' paths as they are from where it runs;
- an eval may start with `import` forms for the expression's own use: the
  expression runs with them, the client is told the module keeps them, and
  a mistake in an import or in the expression after it is at its own line
  of the file the eval says it is from.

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
sys.path.insert(0, str(HERE))
import nrepl  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")

STATE = """(module state)
(import "live")
(import "coil.var" :use [Var var-static])

(defsum Filter (All) (Open) (Finished))

(defstruct Todo [(title i64) (done bool :default false)])

(def the-filter (var-static Filter (All)))

(def the-todo (var-static Todo (Todo :title 1)))

(defn showing [] (-> i64)
  (match (load (.cell the-filter))
    (All [] 0)
    (Open [] 1)
    (Finished [] 2)))
"""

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
(import "state" :as st)

(defstruct Box [(w i64) (h i64)])

(defn b [] (-> i64) (scale 3))

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

# The refactor of dogfooding: a filter by status, where the status has
# variants the filter had. `Finished`, a variant the program may hold, goes,
# so the filter needs a `live/becomes`; without the new Filter, Status's
# `Open` is declared in two sum types.
STATE_CHANGED = """(module state)
(import "live")
(import "coil.var" :use [Var var-static])

(defsum Filter (All) (Only [(status i64)]))
(const ONLY (comptime (match (Filter::Only 2) (Only [s] s) (_ 0))))
(defsum Status (Open [(marks (array u8 ONLY))]) (Done) (Snoozed))
(derive Eq Status)

(defstruct Todo [(title i64) (status Status :default (Status::Done))])

(def the-filter (var-static Filter (All)))

(def the-todo (var-static Todo (Todo :title 1)))

(defn showing [] (-> i64)
  (match (load (.cell the-filter))
    (All [] 0)
    (Only [s] (if (= s ONLY) 1 2))))
"""

# what the forms that need the new `Filter` fail of, once it is left out
REST = "struct 'state.Todo' field 'status': unknown type 'Status'"


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {seen!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        live = work / "live-bin"
        tool = subprocess.run([COIL, "build", "-o", str(live)], cwd=ROOT / "tools" / "live",
                              capture_output=True, text=True)
        if tool.returncode != 0:
            print(f"FAIL live builds\n{tool.stdout}{tool.stderr}")
            return 1
        app, lib, state = work / "app.coil", work / "lib.coil", work / "state.coil"
        app.write_text(APP)
        lib.write_text(LIB)
        state.write_text(STATE)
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

        def hook(path: Path) -> str:
            payload = {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(work),
                       "tool_input": {"file_path": str(path), "old_string": "", "new_string": ""}}
            done = run("hook", stdin=json.dumps(payload))
            out = json.loads(done.stdout) if done.stdout.strip() else {}
            return out.get("reason", "") or out.get("hookSpecificOutput", {}).get("additionalContext", "")

        def edit(path: Path, old: str, new: str) -> None:
            text = path.read_text()
            assert old in text, old
            path.write_text(text.replace(old, new))

        try:
            for _ in range(200):
                if (work / ".nrepl-port").exists() and (work / ".nrepl-port").read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()))

            # ---- a sum change that needs live/becomes, and what fell with it
            state.write_text(STATE_CHANGED)
            said = run("sync").stdout
            blame = said.find("(live/becomes Filter Finished")
            rest = said.find(REST)
            check("the form to blame is said first, with live's diagnostic",
                  0 <= blame and "`Filter` (state.coil:" in said[:blame], said)
            check("and the rest's diagnostic after it, saying those are left out",
                  blame < rest and "with those left out, the rest of the edit does not compile either" in said
                  and said.count(REST) == 1, said)
            check("the forms that did not land with the rest are named once, with where they are",
                  "not landed with it: `ONLY` (state.coil:6), `Status` (state.coil:7), `derive Eq Status` (state.coil:8), "
                  "`Todo` (state.coil:10), `showing` (state.coil:16)" in said, said)
            check("a form that names nothing is named by what it is", "``" not in said, said)
            check("and nothing of it landed", client.eval("(showing)", ns="state").get("value") == "0",
                  client.eval("(showing)", ns="state"))
            state.write_text(STATE)
            done = run("sync")
            check("the files as they were are what the program has",
                  done.returncode == 0 and "already has the files" in done.stdout, done.stdout)

            # ---- with a form that does land, each that does not is said with its own diagnostic
            state.write_text(STATE_CHANGED + "\n(defn apart [] (-> i64) 41)\n")
            said = run("sync").stdout
            check("a form that needs none of those left out lands",
                  client.eval("(apart)", ns="state").get("value") == "41", said)
            check("and each that did not is said with its own diagnostic",
                  "with those left out" not in said and "(live/becomes Filter Finished" in said
                  and "`Status` (state.coil:7)" in said and REST in said
                  and "`showing` (state.coil:16)" in said, said)
            state.write_text(STATE)
            done = run("sync")
            check("put back, the program has the files again", done.returncode == 0, done.stdout)

            # ---- a mistake the compiler comes to only once others are left out is said as well
            state.write_text(STATE_CHANGED + "\n(defn wrong [(t (ptr Todo))] (-> i64) (nowhere-defined t))\n")
            said = run("sync").stdout
            check("a mistake found only in a later round is said, though nothing lands",
                  "nowhere-defined" in said and "(live/becomes Filter Finished" in said, said)
            check("and what the rest fails of is still said once",
                  said.count(REST) == 1, said)
            state.write_text(STATE)
            done = run("sync")
            check("put back once more, the program has the files", done.returncode == 0, done.stdout)

            # ---- held: a save says what of its file waits, not all of it
            check("live hold holds the files", run("hold").returncode == 0, None)
            edit(lib, "(defn scale [(x i64)] (-> i64) (* x 2))",
                 "(defn scale [(x i64)] (-> i64) (* x 2))\n\n(defn twice [(x i64)] (-> i64) (scale (scale x)))")
            said = hook(lib)
            check("a held save of one file says what of it waits",
                  "of this file, waiting to land: `twice` :6" in said and "other files" not in said, said)
            edit(app, "(defn b [] (-> i64) (scale 3))",
                 "(defn b [] (-> i64) (scale 3))\n\n(defn c [] (-> i64) 7)\n(derive Eq Box)")
            said = hook(app)
            check("and another file's save says what of that file waits, and how many of others do",
                  "of this file, waiting to land: `c` :13, `derive Eq Box` :14; and 1 form of other files" in said
                  and "`twice`" not in said, said)
            check("with the files' paths not repeated whole", str(work) not in said, said)
            said = run("sync").stdout
            check("live sync lists everything held, file by file, as the paths are from here",
                  "\n- lib.coil: `twice` :6" in said and "\n- app.coil: `c` :13, `derive Eq Box` :14" in said
                  and str(work) not in said, said)
            done = run("land")
            check("and it lands", done.returncode == 0 and "the running program took:" in done.stdout
                  and "HELD" not in done.stdout, done.stdout)
            check("all of it", client.eval("(c)", ns="app").get("value") == "7"
                  and client.eval("(twice 3)", ns="lib").get("value") == "12",
                  (client.eval("(c)", ns="app"), client.eval("(twice 3)", ns="lib")))

            # ---- the same, held: the save's answer says the form to blame first
            check("live hold holds the files again", run("hold").returncode == 0, None)
            state.write_text(STATE_CHANGED)
            said = hook(state)
            blame = said.find("(live/becomes Filter Finished")
            check("a held save says the form to blame first",
                  0 <= blame and "`Filter` (state.coil:5) does not compile with the rest of the held change"
                  in said[:blame], said)
            check("and that with it left out the rest does not compile either, and what waits with it",
                  blame < said.find("with those left out, the rest of the held change does not compile either")
                  and said.count(REST) == 1
                  and "waiting with it: `ONLY` (state.coil:6), `Status` (state.coil:7), `derive Eq Status` (state.coil:8)" in said, said)
            state.write_text(STATE)
            done = run("land")
            check("a held change taken back lands nothing", done.returncode == 0 and "HELD" not in done.stdout
                  and client.eval("(showing)", ns="state").get("value") == "0", done.stdout)

            # ---- an eval's own imports
            reply = client.eval('(zz/blank? 32)', ns="app")
            check("a module the expression's does not import is not in scope",
                  "eval-error" in reply.get("status", []), reply)
            reply = client.eval('(import "coil.string" :as zz)\n(zz/blank? 32)', ns="app")
            check("an eval's imports are the expression's to use", reply.get("value") == "true", reply)
            check("and the client is told the module keeps them",
                  "the module app now has the imports this eval gave it" in reply.get("notes", ""), reply)
            done = run("eval", '(import "coil.string" :as zy) (zy/blank? 65)', "app")
            check("live eval takes them as well", done.returncode == 0 and done.stdout.strip() == "false"
                  and "now has the imports" in done.stderr, done)
            check("an eval that is only an import is an edit, as before",
                  client.eval('(import "coil.string" :as zx)', ns="app").get("value") == "()",
                  client.eval('(import "coil.string" :as zx)', ns="app"))
            reply = client.eval('(import "coil.string" :as zw)\n(zw/no-such 1)', ns="app",
                                file="notes.coil", line=20, column=1)
            check("a mistake in the expression after them is at its line",
                  "eval-error" in reply.get("status", []) and "notes.coil:21:" in reply.get("err", ""), reply)
            reply = client.eval('(import "coil.no-such-module" :as q)\n1', ns="app",
                                file="notes.coil", line=30, column=1)
            check("and one in an import at the import's",
                  "eval-error" in reply.get("status", []) and "notes.coil:30:" in reply.get("err", "")
                  and "live's mistake" not in reply.get("err", ""), reply)
            done = run("sync")
            check("an eval's imports are no drift", done.returncode == 0 and "drift" not in done.stdout.lower()
                  and "no file says" not in done.stdout, done.stdout)
            client.close()
        finally:
            program.kill()
            program.wait()

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
