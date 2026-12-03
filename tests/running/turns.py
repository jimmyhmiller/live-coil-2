#!/usr/bin/env python3
"""Edits of several clients at once (research round 63): they take turns in the
order they came, and what one waits for is its own, whoever is served meanwhile.

The program's loop holds the struct and waits on `ev`, which lacks `od`.

- One client lays the struct out and puts `od` back, another puts `od` back too,
  at every moment around the first standing aside: the program goes on, and both
  are answered. It panicked, the second having written over how the first one's
  wait had ended.
- What lets the loop go on lands ahead of an edit that waits for it, whenever it
  is sent: it queued behind that edit for good when it came before it had begun
  to wait.
- One that waits for its turn is told so, and can be interrupted there; edits
  land in the order they came, the one interrupted left out.
- A client that goes away as its edit waits, or waits for its turn, holds nobody
  up; and of edits interrupted as the turn passes, each landed or did not, as it
  was answered.
- A save that gives a function other types, with what its old version lacked put
  back, lands with a thread parked on that version, which goes on; one that leaves
  the thread where it is says so, as an eval does.

    tests/running/turns.py         (compiler from $COIL, else `coil`)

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

OD = "(defn od [(n i64)] (-> i64) (if (= n 0) 200 (ev (- n 1))))"
DOG, DOG2 = "(defstruct Dog [(age i64)])", "(defstruct Dog [(tag i64 :default 5) (age i64)])"
FREE = "(defn tick [] (-> i64) (do (ev 4) 1))"
HOLDS = "(defn tick [] (-> i64) (let [d (load (.cell dog))] (ev 4) (.age d)))"
STOPPED = "live: it was interrupted as it waited for the program: nothing of it landed"

APP = f"""(module app)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.slice" :use *)
(import "coil.var" :use [Var var-static])

{DOG}
(def dog (var-static Dog (Dog :age 3)))
(def ticks (var-static i64 0))
(def last (var-static i64 0))
(def stay (var-static i64 0))
(defn age [] (-> i64) (.age (.cell dog)))
(defn ev [(n i64)] (-> i64) (if (= n 0) 100 (od (- n 1))))
{OD}
TICK
(defn count [] (-> i64)
  (do (primitive/store! (.cell last) (tick))
      (primitive/store! (.cell ticks) (+ 1 (primitive/load (.cell ticks))))
      0))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (live/steady
      (do
        (count)
        ; stays in its region while `stay` says so
        (loop (if (= (primitive/volatile-load i64 (.cell stay)) 0) (break) 0))))
    (match (time/Duration::millis 5)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


def main() -> int:
    failures = []

    class Program:
        def __init__(self, what: str, tick: str, watch: bool = False) -> None:
            self.what = what
            self.dir = tempfile.TemporaryDirectory()
            self.work = Path(self.dir.name).resolve()
            self.app = self.work / "app.coil"
            self.text = APP.replace("TICK", tick)
            self.app.write_text(self.text)
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{self.work}", LIVE_WATCH="1" if watch else "0")
            build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                                   cwd=self.work, env=env, capture_output=True, text=True, timeout=900)
            if build.returncode != 0:
                raise SystemExit(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            self.errors = self.work / "stderr.txt"
            with self.errors.open("w") as sink:
                self.process = subprocess.Popen([str(self.work / "app")], cwd=self.work, env=env,
                                                stdout=subprocess.DEVNULL, stderr=sink)
            port = self.work / ".nrepl-port"
            for _ in range(400):
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            self.port = int(port.read_text().strip())
            self.value("(+ 1 2)")

        def __enter__(self) -> "Program":
            return self

        def __exit__(self, kind, error, _trace) -> bool:
            if kind is not None:
                self.check(f"goes through ({error!r})", False, self.errors.read_text()[-600:])
            self.process.kill()
            self.process.wait()
            self.dir.cleanup()
            return kind is not None and issubclass(kind, (OSError, EOFError, TimeoutError))

        def check(self, what: str, ok: bool, seen) -> None:
            print(("ok   " if ok else "FAIL ") + self.what + ": " + what)
            if not ok:
                print(f"     got {str(seen)[-1000:]!r}")
                failures.append(what)

        def value(self, code: str, seconds: float = 30) -> str:
            client = nrepl.Client(self.port, timeout=seconds)
            r = client.eval(code, ns="app")
            client.close()
            return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

        def turning(self, wanted: bool) -> None:
            deadline = time.monotonic() + (10 if wanted else 0.5)
            before = now = int(self.value("(primitive/load (.cell ticks))"))
            while now == before and time.monotonic() < deadline:
                time.sleep(0.05)
                now = int(self.value("(primitive/load (.cell ticks))"))
            self.check("the loop goes on" if wanted else "the loop waits", (now != before) == wanted, (before, now))

        def save(self, *changes) -> None:
            text = self.text
            for old, new in changes:
                assert old in text, old
                text = text.replace(old, new)
            self.app.write_text(text)

        def ask(self, **message) -> "Asked":
            return Asked(self.port, message)

        def parks(self) -> None:
            said = self.value("(live/delete od)")
            self.check("deleting od pauses ev", "(deleted od)" in said and "(paused ev" in said, said)
            self.turning(False)

    class Asked:
        """A request, what its client is told before its reply, and the reply."""
        def __init__(self, port: int, message: dict) -> None:
            self.client = nrepl.Client(port, timeout=300)
            self.id = self.client.send(**message)
            self.told: list[str] = []
            self.stops: list[dict] = []
            self.reply = None
            self.thread = threading.Thread(target=self.read, daemon=True)
            self.thread.start()

        def read(self) -> None:
            try:
                while self.reply is None or (self.stopping and not self.stops):
                    m = self.client.receive()
                    if m.get("id") != self.id:
                        self.stops.append(m)
                    elif "status" in m:
                        self.reply = m
                    else:
                        self.told.append(m.get("err", ""))
            except (OSError, EOFError) as error:
                self.reply = self.reply or {"err": repr(error)}

        stopping = False

        def interrupt(self, by_id: bool) -> None:
            self.stopping = True
            self.client.send(op="interrupt", **({"interrupt-id": self.id} if by_id else {}))

        def wait(self, seconds: float):
            deadline = time.monotonic() + seconds
            while self.reply is None and time.monotonic() < deadline:
                time.sleep(0.02)
            return self.reply

        def waits(self) -> bool:
            """It has no reply, and its client has been told that it waits."""
            deadline = time.monotonic() + 10
            while not self.told and self.reply is None and time.monotonic() < deadline:
                time.sleep(0.05)
            return self.reply is None and any("the edit is waiting" in t for t in self.told)

    with Program("two that overlap", HOLDS) as p:
        alive = True
        for k in range(60):
            p.value(OD)
            p.value("(live/delete od)")
            time.sleep(0.05)
            first = p.ask(op="eval", ns="app", code=(DOG2 if k % 2 == 0 else DOG) + "\n" + OD)
            time.sleep(0.22 + (k * 0.0071) % 0.12)
            second = p.ask(op="eval", ns="app", code=OD)
            a, b = first.wait(15), second.wait(15)
            if p.process.poll() is not None or a is None or b is None:
                p.check(f"at try {k}, the program goes on and both are answered", False,
                        (p.process.poll(), a, b, p.errors.read_text()[-400:]))
                alive = False
                break
        if alive:
            p.check("60 times, the program goes on and both are answered", True, "")
            p.turning(True)

    with Program("what frees the loop, at any moment", HOLDS) as p:
        late = []
        for k, wait in enumerate([0, 0, 0.01, 0.02, 0.04, 0.06, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4]):
            p.value(OD)
            p.value("(live/delete od)")
            time.sleep(0.05)
            first = p.ask(op="eval", ns="app", code=DOG2 if k % 2 == 0 else DOG)
            time.sleep(wait)
            began = time.monotonic()
            b = p.ask(op="eval", ns="app", code=OD).wait(15)
            took = time.monotonic() - began
            a = first.wait(15)
            if a is None or b is None or "(changed Dog)" not in a.get("value", "") or took > 5:
                late.append((wait, round(took, 2), a, b))
        p.check("lands, and then the struct", not late, late)

    with Program("in turn", HOLDS) as p:
        p.parks()
        first = p.ask(op="eval", ns="app", code=DOG2)
        p.check("the first waits for the loop", first.waits(), (first.reply, first.told))
        rest = []
        for k in range(4):
            rest.append(p.ask(op="eval", ns="app", code=f"(defn later [] (-> i64) {k})"))
            time.sleep(0.1)
        saved = p.ask(op="sync")
        deadline = time.monotonic() + 10
        while (not rest[0].told or not saved.told) and time.monotonic() < deadline:
            time.sleep(0.05)
        p.check("one behind it is told that it waits for its turn",
                any("waits for its turn" in t for t in rest[0].told), rest[0].told)
        p.check("and so is a sync", any("waits for its turn" in t for t in saved.told), saved.told)
        rest[1].interrupt(True)
        said = rest[1].wait(5) or {}
        p.check("one is interrupted as it waits for its turn, at once", "interrupted" in said.get("status", [])
                and "as it waited for its turn: nothing of it was done" in said.get("err", ""), said)
        p.check("and the first is told still", first.reply is None, first.reply)
        saved.interrupt(True)
        said = saved.wait(5) or {}
        p.check("a sync is too", "interrupted" in said.get("status", []), said)
        p.value(OD)
        got = [(r.wait(15) or {}).get("value") for r in (first, rest[0], rest[2], rest[3])]
        p.check("the others land in the order they came", None not in got and "(changed Dog)" in got[0]
                and got[1:] == ["((defined later))", "((redefined later))", "((redefined later))"], got)
        p.check("the last one last", p.value("(later)") == "3", p.value("(later)"))

    # ev's own types change in the save that puts back what it lacked
    ev = "(defn ev [(n i64)] (-> i64) (if (= n 0) 100 (od (- n 1))))"
    other = "(defn ev [(n i64) (k i64)] (-> i64) (+ n k))"
    with Program("a thread on what is given other types", "(defn* tick [] (-> i64) (do (ev 4) 1))") as p:
        p.save((OD, ""))
        said = p.ask(op="sync").wait(20)
        p.check("ev is paused", "(paused ev" in (said or {}).get("value", ""), said)
        p.turning(False)
        p.save((OD, ""), (ev, other))
        said = (p.ask(op="sync").wait(20) or {}).get("value", "")
        p.check("given other types and nothing put back, the save is refused, and says why",
                '(rejected "old-code-in-use"' in said and "a thread waits on `app.ev`" in said, said)
        p.save((ev, other), (OD, "(defn od [(n i64)] (-> i64) (+ 200 n))"))
        said = (p.ask(op="sync").wait(20) or {}).get("value", "")
        p.check("with od put back it lands", "(defined od)" in said and "(retyped ev)" in said and "rejected" not in said, said)
        p.turning(True)
        said = (p.ask(op="sync").wait(20) or {}).get("value", "")
        p.check("and leaves nothing to send", said == "()", said)

    with Program("clients that go away", HOLDS) as p:
        p.parks()
        first = p.ask(op="eval", ns="app", code=DOG2)
        p.check("the first waits for the loop", first.waits(), (first.reply, first.told))
        queued = [p.ask(op="eval", ns="app", code=f"(defn gone{k} [] (-> i64) {k})") for k in range(3)]
        saved = p.ask(op="sync")
        time.sleep(1.5)
        # one that waits for its turn, the one that waits for the loop, and a sync
        for r in (queued[1], first, saved):
            r.client.close()
        time.sleep(0.3)
        p.check("the program goes on", p.process.poll() is None and p.value("(+ 1 2)") == "3", p.errors.read_text()[-300:])
        p.value(OD)
        said = [(r.wait(15) or {}).get("value") for r in (queued[0], queued[2])]
        p.check("those that stayed are answered", said == ["((defined gone0))", "((defined gone2))"], said)
        p.turning(True)
        p.check("and an edit after them lands", p.value("(defn after [] (-> i64) 1)") == "((defined after))", "")
        got = [p.value("(gone1)"), p.value("(age)")]
        p.check("what the others sent landed in its turn", got == ["1", "3"], got)
        p.check("the program says nothing is wrong", "panic" not in p.errors.read_text(), p.errors.read_text()[-300:])

    with Program("many that are interrupted as the turn passes", FREE) as p:
        wrong = []
        for k in range(40):
            asked = [p.ask(op="eval", ns="app", code=f"(defn many{n} [] (-> i64) {k})") for n in range(6)]
            time.sleep((k % 8) * 0.004)
            for n in (1, 3, 4):
                asked[n].interrupt(True)
            for n, r in enumerate(asked):
                said = r.wait(20)
                if said is None or ("value" not in said and "interrupted" not in said.get("status", [])):
                    wrong.append((k, n, said))
                elif "value" in said and p.value(f"(many{n})") != str(k):
                    wrong.append((k, n, said, p.value(f"(many{n})")))
                elif "value" not in said and p.value(f"(many{n})") == str(k):
                    wrong.append((k, n, said, "landed"))
        p.check("240 edits, each landed or stopped as it was answered", not wrong, wrong[:4])
        p.check("and the turn is free after them", p.value("(defn after [] (-> i64) 1)") == "((defined after))", "")

    print(f"turns: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
