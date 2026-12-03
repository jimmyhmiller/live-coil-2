#!/usr/bin/env python3
"""What an edit leaves to be compiled later (an edit to a type compiles sixteen of the
functions that use it, and leaves the rest) is the program's as any function is
(research round 66):

- a method, of a type, a trait, a generic impl, is compiled when it is called, and when
  the compiler gets to it, as a function is;
- one defined again, or deleted, before it is compiled, is what that edit says;
- an edit that calls one as it lands, in a `live/init`, or as it makes trait objects
  again, and a constant computed at compile time with one, have it compiled first;
- threads that call one at once all go on;
- two of one name in two modules are each its own.

    tests/running/left_later.py [NAME…]         (compiler from $COIL, else `coil`)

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
N = 30

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "far" :as far)
(import "shapes" :use [P])
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.thread" :as thread)
(import "coil.var" :use [Var var-static])
(defstruct Q [(n i64)])
(def p (var-static P (P :a 1 :b 2)))
(def q (Var :cell (primitive/alloc-static Q)))
(defstruct Box [T] [(v T)])
(deftrait Speak [Self] (speak [(self (ptr Self)) (n i64)] (-> i64)))
(def box (var-static (Box i64) (Box :v 7)))
(def pet (Var :cell (primitive/alloc-static (dyn Speak))))
MANY
(impl [T] (Box T) (gm [(self (ptr (Box T))) (p (ptr P))] (-> i64) (+ 700 (.a p))))
(defn gen [T] [(x T) (p (ptr P))] (-> i64) (+ 800 (.a p)))
(defn use-gen [] (-> i64) (gen 1.5 (.cell p)))
(defn use-gm [] (-> i64) (gm (.cell box) (.cell p)))
(def done (var-static i64 0))
(defn work [] (-> i64) (set done (+ (get done) (fLAST (.cell p)))) 0)

(defn setup! [] (-> i64) (primitive/store! (.cell pet) (.cell d0)) 0)
(defn* main [] (-> i64)
  (setup!)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 10)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""
FAR = """(module far)
(import "shapes" :use [P])
MANY
"""
SHAPES = """(module shapes)
(defstruct P [(a i64) (b i64)])
"""


def many(where: str) -> str:
    out = []
    for i in range(N):
        out.append(f"(defn f{i} [(p (ptr P))] (-> i64) (+ {i + (1000 if where == 'far' else 0)} (.a p)))")
        if where == "app" and i < 16:
            out.append(f"(defstruct D{i} [(k i64)])\n(impl D{i} (m [(self (ptr D{i})) (p (ptr P))] (-> i64) (+ {i} (.a p))))\n"
                       f"(impl Speak D{i} (speak [(self (ptr D{i})) (n i64)] (-> i64) (+ {i} (* n (.a (.cell p))))))\n(def d{i} (var-static D{i} (D{i} :k 0)))")
    return "\n".join(out)


P_MORE = "(defstruct P [(z i64 :default 9) (a i64) (b i64)])"


def main() -> int:
    failures = []
    chosen = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP.replace("MANY", many("app")).replace("LAST", str(N - 1)))
        (work / "far.coil").write_text(FAR.replace("MANY", many("far")))
        (work / "shapes.coil").write_text(SHAPES)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1

        def run(what: str, together, steps) -> None:
            """TOGETHER, `(CODE, NS, WANTED)` each, sent at once, one after another on
            one connection, then STEPS, `(CODE, WANTED)`, each answered before the next."""
            if chosen and not any(c in what for c in chosen):
                return
            (work / ".nrepl-port").unlink(missing_ok=True)
            errors = work / "stderr.txt"
            with errors.open("w") as sink:
                program = subprocess.Popen([str(work / "app")], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=sink)
            wrong, at = [], ""
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=40)
                client.eval("(+ 1 2)", ns="app")

                def judge(code, r, wanted):
                    said = r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
                    if not (said == wanted if isinstance(wanted, str) else all(w in said for w in wanted)):
                        wrong.append((code[:120], wanted, said[:500]))
                at = "what is sent at once"
                sent = [(client.send(op="eval", code=code, ns=ns), code, wanted) for code, ns, wanted in together]
                replies = {}
                while len(replies) < len(sent):
                    m = client.receive()
                    if "status" in m:
                        replies[m["id"]] = m
                for which, code, wanted in sent:
                    judge(code, replies[which], wanted)
                for at, wanted in steps:
                    if at == "wait":
                        time.sleep(wanted)
                    else:
                        judge(at, client.eval(at, ns="app", seconds=40), wanted)
                client.close()
            except (OSError, EOFError) as error:
                wrong.append((repr(error), program.poll(), at))
            finally:
                program.kill()
                program.wait()
            said = errors.read_text()
            if "does not compile" in said or "could not be" in said:
                wrong.append(("standard error", said[:500]))
            print(("FAIL " if wrong else "ok   ") + what, flush=True)
            if wrong:
                for w in wrong[:3]:
                    print(f"     {w}")
                failures.append(what)

        edit = (P_MORE, "shapes", ["(changed P)", "(deferred"])
        calls = [(f"(m (.cell d{i}) (.cell p))", str(i + 1)) for i in (15, 8, 3)]
        calls += [(f"(speak (.cell d{i}) 2)", str(i + 2)) for i in (14, 7, 0)]
        calls += [("(use-gm)", "701"), ("(use-gen)", "801"), (f"(f{N - 1} (.cell p))", str(N)), (f"(far/f{N - 1} (.cell p))", str(N + 1000)),
                  ("(speak (load (.cell pet)) 2)", "2")]
        run("called at once", [edit], calls)
        run("called once the compiler has got to them", [edit], [("wait", 3), *calls])
        last = [N - 1, N - 2, N - 3]
        for k in range(3):
            run(f"defined again before it is compiled ({k + 1})",
                [edit] + [(f"(defn f{i} [(p (ptr P))] (-> i64) (+ 5000 (.a p)))", "app", [f"(redefined f{i})"]) for i in last[:k + 1]],
                [("wait", 2)] + [(f"(f{i} (.cell p))", "5001" if i in last[:k + 1] else str(i + 1)) for i in last] + [(f"(far/f{N - 1} (.cell p))", str(N + 1000))])
        run("a method defined again before it is compiled",
            [edit, ("(impl D15 (m [(self (ptr D15)) (p (ptr P))] (-> i64) (+ 6000 (.a p))))", "app", ["(redefined m)"])],
            [("wait", 2), ("(m (.cell d15) (.cell p))", "6001"), ("(m (.cell d14) (.cell p))", "15")])
        run("deleted before it is compiled", [edit, (f"(live/delete f{N - 2})", "app", [f"(deleted f{N - 2})"])],
            [("wait", 2), (f"(f{N - 2} (.cell p))", ["does-not-compile"]), (f"(f{N - 1} (.cell p))", str(N))])
        run("called by a live/init", [edit, (f"(defstruct Q [(n i64) (k i64)])\n(live/init Q k (f{N - 1} (.cell p)))", "app", ["(changed Q)"])],
            [("(.k (.cell q))", str(N)), *calls])
        run("called by a migration", [edit, (f"(live/migrate (do (set! (.n (.cell q)) (f{N - 1} (.cell p))) 0))", "app", ["(migrated)"])],
            [("(.n (.cell q))", str(N)), *calls])
        run("a constant computed with one", [("(defn at-compile-time [(p (ptr P))] (-> i64) (.a p))", "app", ["(defined at-compile-time)"]), edit,
                                             (f"(const K (comptime (let [(mut here) (P :a 4 :b 5 :z 6)] (f{N - 1} (mut here)))))", "app", ["(defined K)"])],
            [("K", str(N + 3)), *calls])
        run("its struct laid out again before they are compiled", [edit, ("(defstruct P [(a i64) (z i64 :default 9) (y i64 :default 8) (b i64)])", "shapes", ["(changed P)"])],
            [*calls, ("wait", 2), *calls])
        run("trait objects made again with many to compile", [edit, ("(defstruct D0 [(j i64 :default 3) (k i64)])", "app", ["(changed D0)"])],
            [("(speak (load (.cell pet)) 2)", "2"), *calls])

    print(f"left later: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
