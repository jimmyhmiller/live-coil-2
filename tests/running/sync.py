#!/usr/bin/env python3
"""A running program takes what its files say (pad live-coil-2-dev-workflow).

    tests/running/sync.py                  (compiler from $COIL, else `coil`)

The program is built from two files, `shapes.coil` and `app.coil`, and runs.
The files are then edited on disk, as an editor or an agent edits them, and
nREPL's `sync` sends the program the forms each save touched, as one edit:

- a save that changes nothing sends nothing;
- a changed function, a new one and a removed one land as one edit;
- of two changed functions, the one that compiles lands and the other waits,
  with Coil's diagnostic at its line in the file, until it is fixed;
- a struct gains a field with a default, and the value the program holds keeps
  what it had;
- a signature and its callers, changed in two files, land as one edit, and
  nothing pauses;
- an impl the file no longer has stays in the program, and `sync` says so;
- a file that does not read changes nothing, and says where;
- a file that is not the program's is said to be so;
- a form spaced or commented differently, a `defn*` too, is no change;
- a changed `defn*` (`main` too) or macro is not sent, as Coil cannot give the program
  another: it keeps the one it has until it restarts, sync says so, and the
  rest of the save lands; one the file no longer has stays;
- a save that imports a module whose file is new brings that file in: its
  forms land with the save, a module it imports that is new comes too, and
  the program follows the files from then on. The program finds them as its
  build would, from where it was built, whatever directory it runs in.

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

SHAPES = """(module shapes)
(import "live")

(defstruct Box [(w i64) (h i64)])

(defn area [(b Box)] (-> i64)
  (* (.w b) (.h b)))
"""

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])
(import "shapes" :use [Box area])

(def the-box (var-static Box (Box :w 2 :h 3)))

(defn a [] (-> i64) 1)

(defn b [] (-> i64) 2)

(defn gone [] (-> i64) 9)

(defn box-area [] (-> i64)
  (area (.cell the-box)))

(deftrait Named [Self]
  (name [(self (ptr Self))] (-> i64)))

(impl Named Box
  (name [(self (ptr Box))] (-> i64) 7))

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
        shapes, app = work / "shapes.coil", work / "app.coil"
        shapes.write_text(SHAPES)
        app.write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        # run from another directory, with no roots in its environment: the
        # program finds new files from where its build looked
        elsewhere = work / "run"
        elsewhere.mkdir()
        shutil.copy(work / "app", elsewhere / "app")
        shutil.copy(work / "app.state", elsewhere / "app.state")
        program = subprocess.Popen([str(elsewhere / "app")], cwd=elsewhere,
                                   env={k: v for k, v in os.environ.items() if k != "COIL_NAMESPACE_ROOTS"},
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            port_file = elsewhere / ".nrepl-port"
            for _ in range(200):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int(port_file.read_text().strip()))

            def sync(file=None) -> str:
                # a file is named as the program's own `.nrepl-port` client
                # names it, whole: the program runs in another directory
                reply = client.request(op="sync", **({"file": str(work / file)} if file else {}))
                return reply.get("value", repr(reply))

            def value(expr: str) -> str:
                return client.eval(expr, ns="app").get("value", "")

            def edit(path: Path, old: str, new: str) -> None:
                text = path.read_text()
                assert old in text, old
                path.write_text(text.replace(old, new))

            check("sync names itself among the server's operations",
                  "sync" in client.request(op="describe").get("ops", {}), None)

            check("a file the program has as it is sends nothing", sync("app.coil") == "()",
                  sync("app.coil"))

            edit(app, "(defn a [] (-> i64) 1)", "(defn a [] (-> i64) 10)\n\n(defn c [] (-> i64) (+ (a) (b)))")
            edit(app, "(defn gone [] (-> i64) 9)\n", "")
            report = sync("app.coil")
            check("a changed, a new and a removed function land as one edit",
                  report == "((redefined a) (defined c) (deleted gone))", report)
            check("and the program has them", value("(c)") == "12", value("(c)"))

            edit(app, "(defn b [] (-> i64) 2)", "(defn b [] (-> i64)\n  (+ 2 true))")
            edit(app, "(defn a [] (-> i64) 10)", "(defn a [] (-> i64) 100)")
            report = sync()
            line = app.read_text().splitlines().index("(defn b [] (-> i64)") + 1
            check("of two changed functions the one that compiles lands",
                  report.startswith("((redefined a) (pending "), report)
            check("and the other waits, with Coil's diagnostic at its line in the file",
                  f'app.coil" {line} "b" "error: in ' in report and f"app.coil:{line + 1}:8" in report,
                  report)
            check("the program has the new a and the old b", value("(c)") == "102", value("(c)"))
            check("a sync with nothing new says what still waits",
                  sync().startswith('((pending ') and '"b"' in sync(), sync())
            edit(app, "(+ 2 true)", "(+ 2 0)")
            report = sync()
            check("once it is fixed it lands", report == "((redefined b))", report)

            edit(shapes, "(defstruct Box [(w i64) (h i64)])",
                 "(defstruct Box [(w i64) (h i64) (d i64 :default 4)])")
            edit(shapes, "  (* (.w b) (.h b)))", "  (* (* (.w b) (.h b)) (.d b)))")
            report = sync("shapes.coil")
            check("a struct gains a field with a default", "(changed Box)" in report, report)
            check("and what the program holds keeps its values and takes the default",
                  value("(box-area)") == "24", value("(box-area)"))

            edit(shapes, "(defn area [(b Box)] (-> i64)", "(defn area [(b Box) (scale i64)] (-> i64)")
            edit(shapes, "  (* (* (.w b) (.h b)) (.d b)))", "  (* scale (* (* (.w b) (.h b)) (.d b))))")
            edit(app, "  (area (.cell the-box)))", "  (area (.cell the-box) 10))")
            report = sync()
            check("a signature and its caller in two files land as one edit, and nothing pauses",
                  "(retyped area)" in report and "paused" not in report and "pending" not in report,
                  report)
            check("and the program has both", value("(box-area)") == "240", value("(box-area)"))

            edit(app, "(impl Named Box\n  (name [(self (ptr Box))] (-> i64) 7))\n", "")
            report = sync("app.coil")
            check("an impl the file no longer has stays, and sync says so",
                  report.startswith('((kept ') and "(impl Named Box" in report, report)
            check("and the program still has it",
                  value("(name (.cell the-box))") == "7", value("(name (.cell the-box))"))

            text = app.read_text()
            app.write_text(text.replace("(defn c [] (-> i64) (+ (a) (b)))",
                                        "(defn c [] (-> i64) (+ (a) (b))"))
            report = sync("app.coil")
            check("a file that does not read changes nothing, and says where",
                  report.startswith('((unreadable ') and "app.coil" in report, report)
            check("and the program is as it was", value("(c)") == "102", value("(c)"))
            app.write_text(text)

            (work / "other.coil").write_text("(module other)\n(defn x [] (-> i64) 1)\n")
            report = sync("other.coil")
            check("a file that is not the program's is said to be so",
                  report.startswith("((not-in-program "), report)

            (work / "util").mkdir()
            (work / "util" / "deep.coil").write_text(
                "(module deep)\n(import \"live\")\n\n(defn base [] (-> i64) 7)\n")
            (work / "helper.coil").write_text(
                "(module helper)\n(import \"live\")\n(import \"deep\" :use [base])\n\n"
                "(defn twice [(x i64)] (-> i64) (* (base) x))\n")
            edit(app, '(import "shapes" :use [Box area])',
                 '(import "shapes" :use [Box area])\n(import "helper" :use [twice])')
            edit(app, "(defn a [] (-> i64) 100)", "(defn a [] (-> i64) (twice 2))")
            report = sync("app.coil")
            check("a save that imports a module whose file is new brings that file in",
                  "pending" not in report and "(defined twice)" in report and "(defined base)" in report
                  and "(redefined a)" in report, report)
            check("and the program has it", value("(a)") == "14", value("(a)"))
            (work / "helper.coil").write_text((work / "helper.coil").read_text()
                                              .replace("(* (base) x)", "(* 10 (* (base) x))"))
            report = sync()
            check("and follows the new file from then on",
                  report.startswith("((redefined twice)") and "pending" not in report, report)
            check("as the program then shows", value("(a)") == "140", value("(a)"))

            reply = client.eval("(defn b [] (-> i64) 3)", ns="app", file="app.coil", line=14, column=1)
            check("an edit sent as a form still lands", reply.get("value") == "((redefined b))", reply)

            edit(app, "(defn c [] (-> i64) (+ (a) (b)))",
                 "(defn c [] (-> i64) (+ (a) 1))\n\n(defn* probe [] (-> i64) 5)")
            report = sync("app.coil")
            check("a new defn* lands", "(defined probe)" in report and "(redefined c)" in report, report)
            edit(app, "(time/Duration::millis 20)", "(time/Duration::millis 25)")
            edit(app, "(defn* probe [] (-> i64) 5)", "(defn* probe [] (-> i64) 6)")
            edit(app, "(defn c [] (-> i64) (+ (a) 1))", "(defn c [] (-> i64) (+ (a) 2))")
            report = sync("app.coil")
            lines = app.read_text().splitlines()
            main_line = lines.index("(defn* main [] (-> i64)") + 1
            probe_line = lines.index("(defn* probe [] (-> i64) 6)") + 1
            check("a changed defn* is not sent: the program keeps the one it has until it restarts, and says so",
                  f'app.coil" {main_line} "main")' in report and f'app.coil" {probe_line} "probe")' in report
                  and report.count("(restart ") == 2 and "pending" not in report and "rejected" not in report,
                  report)
            check("and the rest of the save lands", "(redefined c)" in report and value("(c)") == "142",
                  (report, value("(c)")))
            check("the program runs the defn* it had", value("(probe)") == "5", value("(probe)"))
            report = sync()
            check("and a later sync says so again, and sends nothing",
                  report.count("(restart ") == 2 and "redefined" not in report, report)
            edit(app, "\n\n(defn* probe [] (-> i64) 6)", "")
            report = sync("app.coil")
            check("a defn* the file no longer has stays, and sync says so",
                  "(kept " in report and "(defn* probe [] (-> i64) 5)" in report
                  and "deleted" not in report and "pending" not in report, report)

            # a macro is a function that takes or returns Code: Coil holds it
            # static, as a defn*
            edit(app, "(defn c [] (-> i64) (+ (a) 2))",
                 "(defn doubled [(x Code)] (-> Code) `(* 2 ~x))\n\n(defn c [] (-> i64) (+ (a) 2))")
            report = sync("app.coil")
            check("a new macro lands", "(defined doubled)" in report and "pending" not in report, report)
            edit(app, "(defn doubled [(x Code)] (-> Code) `(* 2 ~x))", "(defn doubled [(x Code)] (-> Code) `(* 3 ~x))")
            edit(app, "(defn c [] (-> i64) (+ (a) 2))", "(defn c [] (-> i64) (+ (a) 3))")
            report = sync("app.coil")
            macro_line = app.read_text().splitlines().index("(defn doubled [(x Code)] (-> Code) `(* 3 ~x))") + 1
            check("a changed macro is not sent: the program keeps the one it has until it restarts, and says so",
                  f'app.coil" {macro_line} "doubled")' in report and "(redefined c)" in report
                  and "rejected" not in report and "pending" not in report, report)
            edit(app, "(defn c [] (-> i64) (+ (a) 3))", "(defn c [] (-> i64) (+ (a) 4))")
            report = sync("app.coil")
            check("and a later save of the file still lands",
                  "(redefined c)" in report and "rejected" not in report and value("(c)") == "144",
                  (report, value("(c)")))

            # a form is changed when it reads differently, not when it is
            # spaced differently (RULES §2, Jimmy's ruling of 2026-11-24)
            edit(app, "(defn c [] (-> i64) (+ (a) 4))",
                 "(defn c [] (-> i64) (+ (a) 4))\n\n(defn* steady [] (-> i64) 1)")
            report = sync("app.coil")
            check("a new defn* lands", "(defined steady)" in report, report)
            edit(app, "(defn* steady [] (-> i64) 1)", "(defn* steady []\n  (-> i64)   ; one\n  1)")
            report = sync("app.coil")
            check("a defn* spaced and commented differently is no change: no restart is said",
                  '"steady")' not in report and "pending" not in report, report)
            client.close()
        finally:
            program.kill()
            program.wait()

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
