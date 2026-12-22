#!/usr/bin/env python3
"""An edit that waits for a thread (research round 59): it waits only for one
that holds what it lays out anew, what the thread waits for can land ahead of
it, and its client can stop it.

The program's loop calls `ev`, which calls `od`. Deleting `od` pauses `ev`, and
the loop waits there.

- A save that puts `od` back and lays out anew a struct the loop's functions do
  not use lands, and the loop goes on. It waited for good, every later save
  behind it.
- When the loop's function holds the struct, what puts `od` back lands first,
  alone, and the rest once the loop has left its region.
- A function holds it that got it from another, and never names its type: a
  value, a pointer, an argument not passed yet, through a method, a generic, a
  trait object or a function value; also when the edit defines that function
  again. So does one that got a pointer into it, whatever that points at
  (round 60). One that has only a number from it does not.
- Laid out alone it waits: its client is told what for, a sync's as an eval's;
  `od` put back by another client lands ahead of it, and then it lands.
- Interrupted, by its id or by none, an eval or a sync, it is answered
  `interrupted` and nothing of it lands; what waited behind it goes on, and the
  next sync sends it again. So is the watcher's own, and one that waits for a
  thread inside its region.

    tests/running/waiting.py         (compiler from $COIL, else `coil`)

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

# what gives a Dog, or takes one, for functions that never name its type
GIVERS = """(defn got [] (-> Dog) (load (.cell dog)))
(defn give [] (-> (ptr Dog)) (.cell dog))
(defn age-of [(d Dog)] (-> i64) (.age d))
(defn age-at [(d (ptr Dog))] (-> i64) (.age d))
(defn two [(d Dog) (n i64)] (-> i64) (+ n (.age d)))
(defn dogs [] (-> (slice Dog)) (slice::new (.cell dog) 1))
(defn keep [T] [(x T) (n i64)] (-> T) (do (ev n) x))
(defn maybe [] (-> (Option Dog)) (Some (got)))
(defn of-maybe [(m (Option Dog))] (-> i64) (match m (Some [d] (.age d)) (None [] 0)))
(deftrait Has [Self] (has [(s (ptr Self))] (-> i64)))
(impl Has Dog (has [(d (ptr Dog))] (-> i64) (do (ev 4) (.age d))))
(defn any [(T Has)] [(s (ptr T))] (-> i64) (has s))
(defstruct Kennel [(n i64)])
(impl Kennel (gives [(s (ptr Kennel))] (-> (ptr Dog)) (.cell dog)))
(def kennel (var-static Kennel (Kennel :n 1)))
(def giver (var-static (fnptr (cc/NativeCc::C) [] (ptr Dog)) (primitive/fnptr-of give)))
(defn age-cell [] (-> (ptr i64)) (primitive/field (.cell dog) age))
(defn write-cell [(to (ptr (ptr i64)))] (-> i64) (do (primitive/store! to (age-cell)) 0))
(defstruct Pen [(n i64) (d Dog) (m i64)])
(def pen (var-static Pen (Pen :n 1 :d (Dog :age 9) :m 3)))
(defn pen-cell [] (-> (ptr i64)) (primitive/field (.cell pen) m))
(defn low [] (-> i64) (ev 4))
(defn mid [] (-> i64) (low))
"""
HOLDERS = {
    "a value": "(let [d (got)] (ev 4) (age-of d))",
    "a pointer": "(let [d (give)] (ev 4) (age-at d))",
    "an argument not passed yet": "(two (got) (- (ev 4) 100))",
    "in a generic": "(age-of (keep (got) 4))",
    "in an option": "(let [m (maybe)] (ev 4) (of-maybe m))",
    "in a slice": "(let [d (dogs)] (ev 4) (age-of (get d 0)))",
    "a pointer to a field": "(let [d (primitive/field (give) age)] (ev 4) (primitive/load d))",
    "from a method": "(let [d (Kennel::gives (.cell kennel))] (ev 4) (age-at d))",
    "in a trait's method": "(any (give))",
    "in a trait object's method": "(has (primitive/make-dyn Has (give)))",
    "from a function value": "(let [d (primitive/call-ptr (primitive/load (.cell giver)))] (ev 4) (age-at d))",
    "a function's pointer to a field": "(let [q (age-cell)] (ev 4) (primitive/load q))",
    "a pointer a function wrote": "(let [q (primitive/alloc-stack (ptr i64))] (write-cell q) (ev 4) (primitive/load (primitive/load q)))",
    "a pointer past it in another struct": "(let [q (pen-cell)] (ev 4) (primitive/load q))",
    "two calls up": "(let [d (give)] (mid) (age-at d))",
}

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

    with Program("two saves", FREE) as p:
        p.save((OD, ""))
        said = p.ask(op="sync").wait(30)
        p.check("the first pauses ev", "(paused ev" in (said or {}).get("value", ""), said)
        p.turning(False)
        p.save((DOG, DOG2))
        said = p.ask(op="sync").wait(30)
        p.check("the second lands", "(changed Dog)" in (said or {}).get("value", "")
                and "(defined od)" in said["value"] and "(recompiled ev)" in said["value"], said)
        p.turning(True)
        p.check("with the struct's values", p.value("(age)") == "3", p.value("(age)"))
        p.app.write_text(p.text)
        said = p.ask(op="sync").wait(30)
        p.check("and so does one after it", "(changed Dog)" in (said or {}).get("value", ""), said)

    # ev was given other types, with a body that read the struct, and that was
    # undone: the thread is in a function that counts as one that holds it, so
    # what it lacks lands first, and ev calls what is put back (research round 62)
    ev = "(defn ev [(n i64)] (-> i64) (if (= n 0) 100 (od (- n 1))))"
    with Program("two saves, after a version that read it", FREE) as p:
        for text in (p.text.replace(ev, "(defn ev [(n i64) (k i64)] (-> i64) (+ n k (.age (.cell dog))))"), p.text):
            p.app.write_text(text)
            said = p.ask(op="sync").wait(30)
            p.check("ev is given other types, or its own back", "(retyped ev)" in (said or {}).get("value", ""), said)
        p.turning(True)
        p.save((OD, ""))
        said = p.ask(op="sync").wait(30)
        p.check("the first pauses ev", "(paused ev" in (said or {}).get("value", ""), said)
        p.turning(False)
        p.save((DOG, DOG2), ("(= n 0) 100", "(= n 0) 101"))
        said = p.ask(op="sync").wait(30)
        p.check("the second lands whole", "(changed Dog)" in (said or {}).get("value", "")
                and "pending" not in said["value"] and "rejected" not in said["value"], said)
        p.turning(True)
        said = p.ask(op="sync").wait(30)
        p.check("and leaves nothing to send", (said or {}).get("value") == "()", said)

    with Program("the loop holds the struct", HOLDS) as p:
        p.parks()
        said = p.value(OD + "\n" + DOG2)
        p.check("an edit that puts od back and lays it out lands", "(changed Dog)" in said, said)
        p.turning(True)
        got = p.value("(primitive/load (.cell last))")
        p.check("and the loop reads what it held", got == "3", got)

    # a function given its types back is another to what runs it, so it waits
    # for threads inside their regions, and lands before the struct
    with Program("od given its types back", HOLDS) as p:
        said = p.value("(defn od [(n i64) (k i64)] (-> i64) (+ n k))")
        p.check("od given other types pauses ev", "(paused ev" in said, said)
        p.turning(False)
        p.save((DOG, DOG2))
        # the file says od as it was built, so the sync's tracker has nothing to
        # send for it: it is given the other types by a save too
        p.app.write_text(p.text.replace(OD, "(defn od [(n i64) (k i64)] (-> i64) (+ n k))"))
        p.ask(op="sync").wait(30)
        p.save((DOG, DOG2))
        said = p.ask(op="sync").wait(30)
        p.check("a save that gives them back and lays out the struct lands",
                "(changed Dog)" in (said or {}).get("value", "") and "pending" not in said["value"], said)
        p.turning(True)
        got = p.value("(primitive/load (.cell last))")
        p.check("and the loop reads what it held", got == "3", got)

    with Program("a part landed first, then interrupted", HOLDS) as p:
        p.parks()
        p.value("(do (primitive/store! (.cell stay) 1) 0)")
        waiting = p.ask(op="eval", ns="app", code=OD + "\n" + DOG2)
        p.check("the rest waits for the loop, in its region", waiting.waits() and "inside (live/steady)" in waiting.told[0],
                (waiting.reply, waiting.told))
        waiting.interrupt(True)
        said = waiting.wait(10) or {}
        p.check("and what it is answered says what landed", "interrupted" in said.get("status", [])
                and "what a paused function lacked had landed first" in said.get("err", "")
                and "nothing else of it landed" in said["err"], said)

    # nothing in the edit lets the loop go on: it waits, and lands nothing first
    with Program("an edit that does not help", HOLDS) as p:
        p.parks()
        p.save((OD, "(defn new-one [] (-> i64) 1)"), (DOG, DOG2))
        waiting = p.ask(op="sync")
        p.check("waits, and its client is told", waiting.waits(), (waiting.reply, waiting.told))
        got = p.value("(new-one)")
        p.check("and no part of it has landed", got.startswith("ERR does-not-compile"), got)
        p.value(OD)
        said = waiting.wait(20)
        p.check("od put back, all of it lands", "(changed Dog)" in (said or {}).get("value", "")
                and "(defined new-one)" in said["value"], said)

    with Program("od put back ahead", HOLDS) as p:
        p.parks()
        waiting = p.ask(op="eval", ns="app", code=DOG2)
        p.check("the struct laid out alone waits, and its client is told", waiting.waits(), (waiting.reply, waiting.told))
        p.check("for the paused function, inside the one that holds it",
                any("the paused function app.ev" in t and "inside app.tick" in t for t in waiting.told), waiting.told)
        said = p.ask(op="eval", ns="app", code=OD).wait(20)
        p.check("od put back by another client lands ahead of it",
                (said or {}).get("value", "").startswith("((defined od)"), said)
        said = waiting.wait(20)
        p.check("and then it lands", "(changed Dog)" in (said or {}).get("value", ""), said)
        p.turning(True)

    for what, body in HOLDERS.items():
        with Program("held: " + what, f"{GIVERS}(defn tick [] (-> i64) {body})") as p:
            p.parks()
            # an edit that defines the function again as well waits for it too
            again = "\n(defn tick [] (-> i64) (+ 0 (age)))" if what in ("a pointer", "a value") else ""
            waiting = p.ask(op="eval", ns="app", code=DOG2 + again)
            p.check("the struct laid out alone waits", waiting.waits(), (waiting.reply, waiting.told))
            said = p.ask(op="eval", ns="app", code=OD).wait(20)
            p.check("od is put back ahead of it", (said or {}).get("value", "").startswith("((defined od)"), said)
            said = waiting.wait(20)
            p.check("and then it lands", "(changed Dog)" in (said or {}).get("value", ""), said)
            p.turning(True)
            got = p.value("(primitive/load (.cell last))")
            p.check("and the loop reads what it held", got == "3", got)

    with Program("held: only a number from it", f"{GIVERS}(defn tick [] (-> i64) (let [n (age)] (ev 4) n))") as p:
        p.parks()
        said = p.ask(op="eval", ns="app", code=DOG2).wait(20)
        p.check("the struct is laid out with the thread waiting", "(changed Dog)" in (said or {}).get("value", ""), said)
        p.value(OD)
        p.turning(True)

    for what, sync, by_id in (("an eval, by its id", False, True), ("an eval, by no id", False, False),
                              ("a sync, by its id", True, True), ("a sync, by no id", True, False)):
        with Program("interrupted: " + what, HOLDS) as p:
            p.parks()
            p.save((DOG, DOG2), (OD, ""))
            waiting = p.ask(op="sync") if sync else p.ask(op="eval", ns="app", code=DOG2)
            p.check("it waits, and its client is told", waiting.waits(), (waiting.reply, waiting.told))
            behind = p.ask(op="eval", ns="app", code="(defn other [] (-> i64) 9)")
            time.sleep(0.5)
            p.check("an edit behind it waits", behind.reply is None, behind.reply)
            waiting.interrupt(by_id)
            said = waiting.wait(10) or {}
            p.check("the interrupt is answered done", bool(waiting.stops) and waiting.stops[0].get("status") == ["done"],
                    waiting.stops)
            if sync:
                p.check("the sync says what was stopped, and that it is sent again",
                        "(cancelled " in said.get("value", "") and STOPPED in said["value"]
                        and "sent again by the next sync" in said["value"], said)
            else:
                p.check("the eval is answered interrupted",
                        "interrupted" in said.get("status", []) and STOPPED in said.get("err", ""), said)
            p.check("nothing of it landed", p.value("(Dog :age 4)") == "(Dog :age 4)", p.value("(Dog :age 4)"))
            said = behind.wait(20)
            p.check("the edit behind it lands", (said or {}).get("value") == "((defined other))", said)
            p.value(OD)
            p.turning(True)
            said = p.ask(op="sync").wait(30) if sync else {"value": p.value(DOG2)}
            p.check("sent again, it lands", "(changed Dog)" in (said or {}).get("value", ""), said)

    with Program("interrupted: the watcher's own", HOLDS, watch=True) as p:
        p.parks()
        p.save((DOG, DOG2), (OD, ""))
        deadline = time.monotonic() + 15
        while "the edit is waiting" not in p.errors.read_text() and time.monotonic() < deadline:
            time.sleep(0.1)
        p.check("it waits, and says so", "the edit is waiting" in p.errors.read_text(), p.errors.read_text())
        client = nrepl.Client(p.port, timeout=30)
        stop = client.request(op="interrupt")
        p.check("an interrupt with no id is answered done", stop.get("status") == ["done"], stop)
        said = p.value("(defn other [] (-> i64) 9)")
        p.check("and an edit lands after it", said == "((defined other))", said)
        stop = client.request(op="interrupt")
        p.check("with nothing waiting, it is session-idle", "session-idle" in stop.get("status", []), stop)

    with Program("interrupted: waiting for a thread in its region", FREE) as p:
        p.value("(do (primitive/store! (.cell stay) 1) 0)")
        waiting = p.ask(op="eval", ns="app", code="(defn age [] (-> i64) (+ 1 (.age (.cell dog))))")
        p.check("it waits, and its client is told", waiting.waits(), (waiting.reply, waiting.told))
        waiting.interrupt(True)
        said = waiting.wait(10) or {}
        p.check("it is answered interrupted", "interrupted" in said.get("status", []) and STOPPED in said.get("err", ""), said)

    print(f"waiting: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
