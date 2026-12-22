#!/usr/bin/env python3
"""What is so after a sync or a land was interrupted (research round 51,
live-research's r50/after.py):

- a `land` lands all of the held change or none of it: while a form whose
  compile was cancelled is among it, nothing lands and the files stay held, each
  time, until the form changes or the land asks to retry;
- one interrupted before it landed, with nothing of the program's running on at
  compile time, would have ended: the next land, or the next sync, sends all of
  it again as it is;
- a constant that was not computed again with the function that landed is said
  so by each sync, not only the first, until it is computed (a sync that asks to
  retry, or the function changed), defined again, or deleted;
- and the command says so too, and does not exit 0.

    tests/running/after_interrupt.py         (compiler from $COIL, else `coil`)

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
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.var" :use [Var])
(def slow (Var :cell (primitive/alloc-static i64)))
(defn nap [(ms i64)] (-> i64) (match (time/Duration::millis ms) (Ok [d] (do (time/sleep d) 0)) (Err [_] 0)))
(defn turn [] (-> i64) (nap (primitive/load (.cell slow))))
(defn spin [] (-> i64) (loop 0) 0)
(defn fsum [(n i64)] (-> i64) (let [(mut t) 0] (for [i (range 0 n)] (set! t (+ (load t) i))) (load t)))
(const S (comptime (fsum 6)))
(const S2 (comptime (fsum 5)))
(defn probe [] (-> i64) (+ (* 1000 S) S2))
(defn fa [] (-> i64) 0)
(defn fb [] (-> i64) 0)
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop (live/steady (turn)) (nap 2))
  0)
"""

SUM = "(let [(mut t) 0] (for [i (range 0 n)] (set! t (+ (load t) i))) (load t))"


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {str(seen)[:1500]!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        app = work / "app.coil"
        app.write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        tool = subprocess.run([COIL, "build", "src/live_cli.coil", "-o", str(work / "live")],
                              cwd=ROOT / "tools/live", env=dict(os.environ, COIL_NAMESPACE_ROOTS="src:../../src"),
                              capture_output=True, text=True, timeout=900)
        check("the command builds", tool.returncode == 0, tool.stdout + tool.stderr)
        program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file = work / ".nrepl-port"
            for _ in range(400):
                if port_file.exists() and port_file.read_text().strip():
                    break
                time.sleep(0.05)
            c = nrepl.Client(int(port_file.read_text().strip()), timeout=60)

            def value(code: str) -> str:
                r = c.eval(code, ns="app", seconds=60)
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def ask(op: str, **more) -> str:
                return c.request(op=op, seconds=90, **more).get("value", "")

            def interrupted(delay: float, op: str, **more) -> tuple[str, list]:
                """OP, interrupted DELAY after it is sent: what it and the
                interrupt were answered."""
                sent = c.send(op=op, **more)
                time.sleep(delay)
                stop = c.send(op="interrupt", **{"interrupt-id": sent})
                got: dict = {}
                end = time.monotonic() + 60
                while len(got) < 2 and time.monotonic() < end:
                    m = c.receive()
                    if m.get("id") in (sent, stop) and "status" in m:
                        got[m["id"]] = m
                return got.get(sent, {}).get("value", ""), got.get(stop, {}).get("status", [])

            def both() -> tuple[str, str]:
                return value("(fa)"), value("(fb)")

            def saved(a: int, b: int, more: str = "", fsum: str = SUM) -> None:
                app.write_text(APP.replace("(defn fa [] (-> i64) 0)", f"(defn fa [] (-> i64) {a})")
                               .replace("(defn fb [] (-> i64) 0)", f"(defn fb [] (-> i64) {b})")
                               .replace(SUM, fsum) + more)

            check("the program answers", value("(probe)") == "15010", value("(probe)"))

            # a held change with a constant whose comptime runs on
            ask("hold")
            saved(1, 1, "(const U (comptime (spin)))\n")
            said, stop = interrupted(1.5, "land")
            check("a land whose constant runs on is interrupted", stop == ["done"] and "(cancelled " in said, (said, stop))
            check("and none of it lands", both() == ("0", "0"), both())
            for again in ("again", "and once more"):
                said = ask("land")
                check(f"a land of it as it is lands none of it, {again}",
                      both() == ("0", "0") and "(redefined" not in said, (said, both()))
                check(f"says the form that keeps it back, and holds the files, {again}",
                      "(cancelled " in said and said.count("(holding)") >= 1 and said.endswith("(holding))"), said)
            said, stop = interrupted(1.5, "land", retry="1")
            check("a land that asks to retry sends it again, which runs on again",
                  stop == ["done"] and "(cancelled " in said and both() == ("0", "0"), (said, stop, both()))
            saved(1, 1, "(const U 5)\n")
            said = ask("land")
            check("once the form is changed the land lands all of it",
                  both() == ("1", "1") and "(defined U)" in said and "(holding)" not in said, (said, both()))
            check("and the files are not held", ask("sync") == "()", ask("sync"))

            # one interrupted as it waits to land
            value("(do (primitive/store! (.cell slow) 700) 0)")
            ask("hold")
            saved(2, 2, "(const U 5)\n")
            said, stop = interrupted(0.35, "land")
            value("(do (primitive/store! (.cell slow) 0) 0)")
            if stop == ["done"]:
                check("a land interrupted as it was about to land lands none of it",
                      both() == ("1", "1") and "(cancelled " in said and "sent again by the next sync" in said, (said, both()))
                said = ask("land")
                check("and the next land lands all of it", both() == ("2", "2") and "(holding)" not in said, (said, both()))
            else:
                check("the interrupt of a land came in time", False, (said, stop))
            value("(do (primitive/store! (.cell slow) 700) 0)")
            saved(3, 3, "(const U 5)\n")
            said, stop = interrupted(0.35, "sync")
            value("(do (primitive/store! (.cell slow) 0) 0)")
            check("a sync interrupted so lands none of it", stop == ["done"] and both() == ("2", "2"), (said, stop, both()))
            said = ask("sync")
            check("and the next sync, which does not ask to retry, lands it", both() == ("3", "3"), (said, both()))
            check("and then has nothing to say", ask("sync") == "()", ask("sync"))

            # one interrupted anywhere in a compile that would have ended
            wrong = []
            for i in range(24):
                saved(100 + i, 200 + i, "(const U 5)\n")
                said, stop = interrupted(0.003 * i, "sync")
                seen = both()
                whole = seen == (str(100 + i), str(200 + i))
                if stop == ["done"] and (whole or str(100 + i) in seen or str(200 + i) in seen):
                    wrong.append((i, "done, and landed", seen, said))
                ask("sync")
                if both() != (str(100 + i), str(200 + i)):
                    wrong.append((i, "the next sync did not land it", both(), said))
            check("a sync of plain functions, interrupted at any moment, lands none or all, and the next lands them",
                  not wrong, wrong[:2])
            saved(3, 3, "(const U 5)\n")
            ask("sync")

            # constants left behind what computes them
            loops = "(let [(mut t) 0] (loop (set! t (+ (load t) n))) (load t))"
            saved(3, 3, "(const U 5)\n", loops)
            said, stop = interrupted(1.5, "sync")
            check("a sync interrupted as it computes constants again says which it did not",
                  stop == ["done"] and "(redefined fsum)" in said and "(not-computed-again " in said, (said, stop))
            # the command that stops it says only what is so: the function has
            # landed, and what computes the constants with it is what stops
            sent = c.send(op="sync", retry="1")
            time.sleep(1.5)
            told = subprocess.run([str(work / "live"), "interrupt"], cwd=work, capture_output=True, text=True, timeout=90)
            check("`live interrupt` of that says what it stopped lands nothing, not that nothing landed",
                  told.returncode == 0 and "is cancelled, and lands nothing" in told.stdout
                  and "nothing of it landed" not in told.stdout, (told.returncode, told.stdout, told.stderr))
            while True:
                m = c.receive()
                if m.get("id") == sent and "status" in m:
                    break
            check("and the sync it stopped says which constants are behind",
                  "(not-computed-again " in m.get("value", ""), m)
            for again in ("the next sync", "and the one after"):
                said = ask("sync")
                check(f"so does {again}", "(not-computed-again " in said and " S)" in said and " S2)" in said, said)
            told = subprocess.run([str(work / "live"), "sync"], cwd=work, capture_output=True, text=True, timeout=90)
            check("and the command, which does not say it has everything",
                  told.returncode == 1 and "was not computed again" in told.stdout, (told.returncode, told.stdout, told.stderr))
            saved(4, 3, "(const U 5)\n", loops)
            said = ask("sync")
            check("a sync of something else lands it, and says so still",
                  "(redefined fa)" in said and "(not-computed-again " in said, said)
            check("they keep the values they had", value("(probe)") == "15010", value("(probe)"))
            said, stop = interrupted(1.5, "sync", retry="1")
            check("one that asks to retry computes them, which runs on again",
                  stop == ["done"] and "(not-computed-again " in said, (said, stop))
            value("(defn fsum [(n i64)] (-> i64) (* n 2))")
            said = ask("sync")
            check("once the function ends, as an eval has it, they are still said to be behind",
                  "(not-computed-again " in said, said)
            said = ask("sync", retry="1")
            check("and a sync that asks to retry computes them, with nothing else to send",
                  "(redefined S)" in said and "(redefined S2)" in said and "(not-computed-again " not in said
                  and value("(probe)") == "12010", (said, value("(probe)")))
            said = ask("sync")
            check("after which nothing is said of them", "(not-computed-again " not in said, said)

            # one defined again otherwise is behind no longer
            saved(4, 3, "(const U 5)\n", loops.replace("(load t) n", "(load t) n 1"))
            said, stop = interrupted(1.5, "sync")
            check("constants are left behind again", stop == ["done"] and " S2" in said, (said, stop))
            said = value("(const S 7)")
            check("one is defined again", "(redefined S)" in said, said)
            said = ask("sync")
            check("and is not said to be behind, where the other is", " S2)" in said and " S)" not in said.split("(drift")[0], said)
            # `retry` as a client may write it (research round 72)
            said, stop = interrupted(1.5, "sync", retry="true")
            check("`retry` \"true\" asks for it too, and runs on again", stop == ["done"] and " S2" in said, (said, stop))
            r = c.request(op="sync", retry="false")
            check("\"false\" does not, and is answered", " S2)" in r.get("value", ""), r)
            r = c.request(op="sync", retry="yes please")
            check("anything else is refused, and said to be", r.get("ex") == "not-implemented" and "yes please" in r.get("err", ""), r)
            check("the program goes on", value("(+ 1 2)") == "3" and program.poll() is None, program.poll())
        finally:
            program.kill()
            program.wait()
    print(f"after interrupt: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
