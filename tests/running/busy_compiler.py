#!/usr/bin/env python3
"""A program that compiles in a `coil.jit` session of its own while it is edited (round 74,
c9c3gwrq4e9). Coil compiles for one thread of a process at a time and refuses another's
at once: live waits and sends the same again, and the program's compile goes on.

- an edit, an expression, a sync, a check of held files and the first request of all, sent
  while a compile of the program's own runs, are answered once it has ended, as ever;
- one that waits so is interrupted at once, and nothing of it lands;
- an edit that has the program to itself when it finds the compiler taken gives it back:
  what the program compiles may wait for a thread of its own that waits for the program;
- edits land while the program compiles over and over, one right after the other.

    tests/running/busy_compiler.py         (compiler from $COIL, else `coil`)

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

# `want!`: how long the next compile of the program's own takes (ms), 0 for none, or -1 for
# one after the other. The program's own clock runs it: no request is answered meanwhile.
APP = """(module app)
(import "live.api" :as live)
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.jit" :as jit)
(import "coil.alloc" :use [malloc-allocator])
(import "coil.atomic" :as atomic)
(import "coil.string" :use *)
(import "coil.fmt" :use *)
(import "coil.thread" :use *)
(import "coil.time" :as time)

(defstruct Host [(want i64) (compiled i64) (failed i64) (steps i64) (inside i64) (needs i64) (stay i64) (later i64)])
(defn* host [] (-> (ptr Host)) (primitive/alloc-static Host))
(defn* rest! [(ms i64)] (-> i64) (match (time/Duration::millis ms) (Ok [d] (do (time/sleep d) 0)) (Err [_] 1)))

(defstruct P [(x i64) (y i64)])
(def p (primitive/alloc-static P (P :x 3 :y 4)))
(defn y-of [] (-> i64) (.y p))
(defn f [] (-> i64) 1)
(defn step [] (-> i64) (do (atomic/add (primitive/field (host) steps) 1) (y-of)))
(defn want! [(ms i64)] (-> i64) (do (atomic/store (primitive/field (host) want) ms) 0))
(defn needs! [(n i64)] (-> i64) (do (atomic/store (primitive/field (host) needs) n) 0))
(defn stay! [(ms i64) (later i64)] (-> i64)
  (do (atomic/store (primitive/field (host) later) later) (atomic/store (primitive/field (host) stay) ms) 0))
(defn compiled [] (-> i64) (atomic/read (primitive/field (host) compiled)))
(defn failed [] (-> i64) (atomic/read (primitive/field (host) failed)))

; what the program's own compile calls as it runs: it takes its time, and then waits for
; the worker to have gone round as often as it is told
(defn* slow :cc (cc/NativeCc::C) [] (-> i64)
  (let [h (host) ms (atomic/read (primitive/field h want))]
    (atomic/store (primitive/field h inside) 1)
    (when (> ms 0) (rest! ms) 0)
    (let [upto (+ (atomic/read (primitive/field h steps)) (atomic/read (primitive/field h needs)))]
      (loop (if (>= (atomic/read (primitive/field h steps)) upto) (break) (rest! 1))))
    (atomic/store (primitive/field h inside) 0)
    7))

(defn* worker [(arg (ptr i8))] (-> (ptr i8))
  (loop (live/steady (step)) (rest! 2))
  arg)
; stays in a region of the program as long as it is told, once, in a function that uses P
; itself: an edit of P compiles it again, and waits for it. Shortly before it leaves, the
; program begins a compile of its own, as long as `later` says
(defn lingers [(ms i64)] (-> i64)
  (do (rest! ms)
      (atomic/store (primitive/field (host) want) (atomic/read (primitive/field (host) later)))
      (rest! 250)
      (.y p)))
(defn* lingerer [(arg (ptr i8))] (-> (ptr i8))
  (loop
    (let [ms (atomic/read (primitive/field (host) stay))]
      (when (> ms 0)
        (atomic/store (primitive/field (host) stay) 0)
        (live/steady (lingers ms))
        0))
    (rest! 2))
  arg)

(defn* compiles [(arg (ptr i8))] (-> (ptr i8))
  (let [h (host) (mut s) (jit/jit-session-new (malloc-allocator))]
    (jit/jit-session-set-quiet! (mut s) true)
    (loop
      (let [want (atomic/read (primitive/field h want))]
        (if (= want 0)
            (rest! 1)
            (let [(mut b) (StringBuilder::new (malloc-allocator))]
              (format! (mut b) "(module own{}) (import \\"coil.primitive\\" :as p) (import \\"coil.cc\\" :as cc) (defn through [(at i64)] (-> i64) (p/call-ptr (p/cast (fnptr (cc/NativeCc::C) [] i64) (p/cast (ptr i8) at)))) (defn f [] (-> i64) (comptime (through {})))"
                       (+ (atomic/read (primitive/field h compiled)) (atomic/read (primitive/field h failed)))
                       (primitive/cast i64 (primitive/cast (ptr i8) (primitive/fnptr-of slow))))
              (let [status (jit/jit-compile! (mut s) (as-str (load b)))]
                ; live may be compiling: then the program tries again, as it has to
                (cond (= status 0)
                        (do (atomic/add (primitive/field h compiled) 1)
                            (when (> want 0) (atomic/store (primitive/field h want) 0) 0)
                            0)
                      (jit/jit-busy? (mut s)) (rest! 1)
                      :else (do (atomic/add (primitive/field h failed) 1)
                                (atomic/store (primitive/field h want) 0)
                                0)))
              (free! (mut b))
              0))))
    arg))

(defn* on-a-thread! [(f (fnptr (cc/NativeCc::C) [(ptr i8)] (ptr i8)))] (-> i64)
  (let [t (primitive/cast (ptr Thread) (primitive/alloc-stack Thread))]
    (Thread::spawn t f (primitive/cast (ptr i8) 0))
    0))

(defn* main [] (-> i64)
  (atomic/store (primitive/field (host) want) AT-FIRST)
  (on-a-thread! (primitive/fnptr-of compiles))
  (on-a-thread! (primitive/fnptr-of worker))
  (on-a-thread! (primitive/fnptr-of lingerer))
  (loop (rest! 20))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[-1500:]!r}", flush=True)
            failures.append(what)

    def run(at_first: int, go) -> None:
        with tempfile.TemporaryDirectory(prefix="live-busy-") as tmp:
            work = Path(tmp).resolve()
            app = work / "app.coil"
            app.write_text(APP.replace("AT-FIRST", str(at_first)))
            env = dict(os.environ, LIVE_WATCH="0", COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}",
                       LIVE_STATE=str(work / "app.state"))
            build = subprocess.run([COIL, "build", "app.coil", "--use", "live", "--use", "live.nrepl", "-o", "app",
                                    "--emit-state", "app.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            if build.returncode:
                check("the program builds", False, build.stdout + build.stderr)
                return
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                go(app, lambda: nrepl.Client(int(port.read_text().strip()), timeout=60))
            except (OSError, EOFError, TimeoutError) as error:
                check(f"the program answers ({error!r})", False, program.poll())
            finally:
                program.kill()
                program.wait()

    def said(r: dict) -> str:
        return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

    def steps(app, client) -> None:
        c = client()
        ev = lambda code, **more: said(c.eval(code, ns="app", **more))  # noqa: E731
        check("the program is asked", ev("(y-of)") == "4", ev("(y-of)"))

        def while_compiling(ms: int, what: str, send, ok) -> None:
            before = ev("(compiled)")
            ev(f"(want! {ms})")
            time.sleep(0.25)   # the program's thread has begun by then
            start = time.time()
            got = send()
            took = time.time() - start
            check(f"{what}, sent while the program compiles, is answered once that has ended", ok(got) and took > ms / 1000 / 3,
                  (got, took))
            for _ in range(200):
                if ev("(compiled)") != before:
                    break
                time.sleep(0.05)
            check("and the program's own compile went on", ev("(failed)") == "0" and int(ev("(compiled)")) == int(before) + 1,
                  (before, ev("(compiled)"), ev("(failed)")))

        while_compiling(1500, "an edit", lambda: ev("(defn f [] (-> i64) 2)"), lambda g: "(redefined f)" in g)
        check("and the edit landed", ev("(f)") == "2", ev("(f)"))
        while_compiling(1500, "an expression", lambda: ev("(+ (f) 40)"), lambda g: g == "42")

        app.write_text(app.read_text().replace("(defn f [] (-> i64) 1)", "(defn f [] (-> i64) 3)"))
        while_compiling(1500, "a sync", lambda: said(c.request(op="sync")), lambda g: "(redefined f)" in g)
        check("and what it sent landed", ev("(f)") == "3", ev("(f)"))

        # interrupted as it waits
        ev("(want! 4000)")
        time.sleep(0.25)
        other = client()
        start = time.time()
        waits = other.send(op="eval", code="(defn f [] (-> i64) 99)", ns="app", session="")
        time.sleep(0.5)
        other.send(op="interrupt", **{"interrupt-id": waits})
        answer = {}
        while answer.get("id") != waits or "done" not in answer.get("status", []):
            answer = other.receive()
        took = time.time() - start
        check("an edit that waits for the program's compile is interrupted at once",
              "interrupted" in answer.get("status", []) and took < 2.5, (answer, took))
        check("and says what it waited for", "compiles something of its own" in answer.get("err", ""), answer)
        check("and nothing of it landed", ev("(f)") == "3", ev("(f)"))
        check("and the next edit lands", "(redefined f)" in ev("(defn f [] (-> i64) 4)") and ev("(f)") == "4", ev("(f)"))
        other.close()

        # the edit stands aside for the thread that lingers, and has the program when that
        # leaves; by then the program compiles, and what it compiles waits for the worker
        ev("(needs! 5)")
        ev("(stay! 1500 2500)")
        time.sleep(0.1)
        other = client()
        start = time.time()
        sent = other.send(op="eval", code="(defstruct P [(z i64 :default 7) (x i64) (y i64)])", ns="app")
        answer = {}
        end = time.time() + 40
        try:
            while answer.get("id") != sent or "done" not in answer.get("status", []):
                other.socket.settimeout(max(0.1, end - time.time()))
                answer = other.receive()
        except (TimeoutError, OSError) as error:
            answer = {"err": repr(error)}
        check("an edit that has the program gives it back while the program compiles",
              "(changed P)" in answer.get("value", ""), answer)
        # what was left of the thread's 1.5 s, and the compile's 2.5
        check("and it waited for that compile", time.time() - start > 3.2, time.time() - start)
        check("and it landed", ev("(.z p)") == "7" and ev("(y-of)") == "4", (ev("(.z p)"), ev("(y-of)")))
        check("and the program's compile ended", ev("(failed)") == "0", ev("(failed)"))
        ev("(needs! 0)")
        other.close()

        # one compile right after the other
        before = int(ev("(compiled)"))
        ev("(want! -1)")
        start = time.time()
        bad = [g for n in range(20) for g in [ev(f"(defn f [] (-> i64) {100 + n})")] if "(redefined f)" not in g]
        took = time.time() - start
        now = ev("(f)")
        ev("(want! 0)")
        check("twenty edits land while the program compiles over and over", not bad and now == "119", (bad[:2], now, took))
        check("and the program compiled meanwhile", int(ev("(compiled)")) > before and ev("(failed)") == "0",
              (before, ev("(compiled)"), ev("(failed)")))
        print(f"     20 edits took {took:.1f} s, and the program compiled {int(ev('(compiled)')) - before} times")
        c.close()

    run(0, steps)

    def first(app, client) -> None:
        c = client()
        start = time.time()
        got = said(c.eval("(y-of)", ns="app"))
        check("the first request of all, sent while the program compiles, is answered", got == "4", (got, time.time() - start))
        c.close()

    run(2500, first)
    print(f"busy compiler: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
