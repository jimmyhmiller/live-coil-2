#!/usr/bin/env python3
"""A migration is a file of its own, sent once with the edit it is for.

    tests/running/migrations.py            (compiler from $COIL, else `coil`)

A migration says how the values a program holds become values of a type an
edit changes. It describes the change, not the program, so it is not in the
program's files: it waits in `.live/migrations/NAME.coil`, beside the running
program, and `sync` sends it with the edit it is for.

- A struct gains a field with no default: without a migration the edit waits,
  with live's diagnostic saying what to write.
- With one, the struct and its migration land as one edit. The value the
  program holds takes what the migration says, and the migration moves to
  `.live/migrations/applied/`, so it is not sent again.
- A migration that does not compile waits, with Coil's diagnostic, and so does
  the edit it is for. Once it is fixed both land.
- A migration with no edit to go with it does not land: live says it is for
  nothing the edit does, the rest of the edit lands, and it waits where it is.
- A sum's variant that changes with no migration waits, with live's
  diagnostic at the variant as the file now has it; only what needs the
  change waits with it. With the migration, it lands.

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

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "coil.var" :use [Var var-static])

(defstruct Box [(w i64) (h i64)])

(def the-box (var-static Box (Box :w 2 :h 3)))

(defn width [] (-> i64) (.w (.cell the-box)))

(defsum Pet (Cat [(lives i64)]) (Dog))

(def the-pet (var-static Pet (Cat 9)))

(defn lives [] (-> i64) (match (load (.cell the-pet)) (Cat [n] n) (Dog [] 0)))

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
        app = work / "app.coil"
        app.write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        program = subprocess.Popen([str(work / "app")], cwd=work,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                if (work / ".nrepl-port").exists() and (work / ".nrepl-port").read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()))
            waiting = work / ".live" / "migrations"
            applied = waiting / "applied"

            def sync() -> str:
                return client.request(op="sync").get("value", "")

            def value(expr: str) -> str:
                return client.eval(expr, ns="app").get("value", "")

            app.write_text(APP.replace("(defstruct Box [(w i64) (h i64)])",
                                       "(defstruct Box [(w i64) (h i64) (area i64)])")
                              .replace("(Box :w 2 :h 3)", "(Box :w 2 :h 3 :area 6)"))
            report = sync()
            check("a field with no default and no migration waits, saying what to write",
                  report.startswith('((pending ') and "(live/init Box area VALUE)" in report, report)

            waiting.mkdir(parents=True)
            (waiting / "001-area.coil").write_text(
                "(module app)\n(live/init Box area (* 100 (* (.w old) (.h old))))\n")
            report = sync()
            check("with a migration, the struct and the migration land as one edit",
                  "(changed Box)" in report and "(migrated " in report and "pending" not in report,
                  report)
            check("and the value the program holds takes what the migration says",
                  value("(.area (.cell the-box))") == "600", value("(.area (.cell the-box))"))
            check("and the migration is put with the applied ones, not sent again",
                  not (waiting / "001-area.coil").exists() and (applied / "001-area.coil").exists()
                  and sync() == "()", sorted(str(p) for p in waiting.rglob("*")))

            app.write_text(app.read_text().replace("(defstruct Box [(w i64) (h i64) (area i64)])",
                                                   "(defstruct Box [(w i64) (h i64) (area i64) (depth i64)])")
                                          .replace("(Box :w 2 :h 3 :area 6)", "(Box :w 2 :h 3 :area 6 :depth 1)"))
            (waiting / "002-depth.coil").write_text("(module app)\n(live/init Box depth (+ (.w old) true))\n")
            report = sync()
            check("a migration that does not compile waits, with Coil's diagnostic at its line",
                  '(pending-migration ' in report and "002-depth.coil:2:" in report, report)
            check("and so does the edit it is for", '(pending ' in report and '"Box"' in report, report)
            check("and the program holds what it held", value("(.area (.cell the-box))") == "600",
                  value("(.area (.cell the-box))"))
            (waiting / "002-depth.coil").write_text("(module app)\n(live/init Box depth (+ (.w old) 5))\n")
            report = sync()
            check("once it is fixed both land",
                  "(changed Box)" in report and "(migrated " in report and "pending" not in report,
                  report)
            check("with the value it says", value("(.depth (.cell the-box))") == "7",
                  value("(.depth (.cell the-box))"))

            (waiting / "003-stray.coil").write_text("(module app)\n(live/init Box depth 0)\n")
            app.write_text(app.read_text().replace("(defn width [] (-> i64) (.w (.cell the-box)))",
                                                   "(defn width [] (-> i64) (* 2 (.w (.cell the-box))))"))
            report = sync()
            check("a migration with no edit to go with it does not land, and says why at its line",
                  report.startswith("((redefined width) (pending-migration ")
                  and "is for nothing it does" in report and "003-stray.coil:2:1" in report, report)
            check("and waits where it is", (waiting / "003-stray.coil").exists(),
                  sorted(str(p) for p in waiting.rglob("*")))
            (waiting / "003-stray.coil").unlink()

            app.write_text(app.read_text()
                           .replace("(defsum Pet (Cat [(lives i64)]) (Dog))",
                                    ";; what keeps the program company\n\n(defsum Pet\n  (Cat [(lives i64) (age i64)])\n  (Dog))")
                           .replace("(Cat [n] n)", "(Cat [n _] n)")
                           .replace("(var-static Pet (Cat 9))", "(var-static Pet (Cat 9 0))"))
            report = sync()
            line = app.read_text().splitlines().index("  (Cat [(lives i64) (age i64)])") + 1
            check("a variant that changes with no migration waits, saying what to write at the edit's own line",
                  "(live/becomes Pet Cat VALUE)" in report and f"app.coil:{line}:4" in report, report)
            check("and only what needs it waits: the edit is not refused whole",
                  "(rejected " not in report, report)
            (waiting / "004-age.coil").write_text("(module app)\n(live/becomes Pet Cat (Cat lives 2))\n")
            report = sync()
            check("with the migration, the sum and its users land",
                  "(changed Pet)" in report and "pending" not in report, report)
            check("and the value the program holds is what it says", value("(lives)") == "9", value("(lives)"))
            client.close()
        finally:
            program.kill()
            program.wait()

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
