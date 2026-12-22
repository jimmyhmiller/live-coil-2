#!/usr/bin/env python3
"""Memory across many edits: what a running program holds is a function of
the program and its data, never of how many edits it has taken (coexist,
"No unbounded memory growth"; the research's recommendation 9).

    tests/running/soak.py [EDITS]          (compiler from $COIL, else `coil`)

A program holding a struct in a global and ten thousand in a list, and a
trait object of a struct of its own, takes EDITS edits of each kind, one
after another, and the memory it has resident is read after each edit past a
warm-up. The compiler's pool is compacted now and then, so that rises and
falls: what is compared is the lowest reading early in the run and the lowest
late in it.

- a function defined again;
- a struct laid out anew, back and forth between two layouts, with every
  value of it built again (the global's cell, the list's storage);
- the trait object's struct laid out anew the same way.

What each kind costs per edit, past the warm-up, is said, and must stay under
its budget:

- a function defined again: the compiler state each submission keeps (about
  6 KB, filed in coil-bugs as needing a provenance collector over the state),
  with room for the allocator's rounding: 64 KB;
- a type laid out anew: Coil keeps every generic instance made at each
  retired version of a type (`live-coil-factory-bugs`, "Generic instances made
  at a retired struct are never given back"; `bugs/retired_type_instances.coil`),
  about 100 to 120 KB an edit, so these are not bounded until Coil gives
  them back. The budget, 200 KB, is what a value built again and not given
  back would break: the list's old storage alone is 160 to 240 KB. What live
  defines for an edit only to land it is retired by the next submission.

The object a trait object points at, in the program's own memory, is built
again in memory of its own and the memory it had is left as it is (ruling 7,
2026-11-28): that costs its size per edit, which its budget adds.

`SOAK_KINDS=0,2` runs only those kinds, by their place in the list.

Exit 0 when each kind stays under its budget.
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

EDITS = int(sys.argv[1]) if len(sys.argv) > 1 else 200
WARM = 30
# KB a kind of edit may cost each time, past the warm-up (see above)
FUNCTION_BUDGET_KB = 64
TYPE_BUDGET_KB = 200

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.alloc" :as alloc)
(import "coil.alloc" :use [malloc-allocator])
(import "coil.arraylist" :use *)
(import "coil.var" :use [Var var-static])

(defstruct Point [(x i64) (y i64)])
(def kept (var-static Point (Point :x 3 :y 4)))
(def points (Var :cell (primitive/alloc-static (ArrayList Point))))
(deftrait Speak [Self] (speak [(self (ptr Self))] (-> i64)))
(defstruct Dog [(age i64)])
(impl Speak Dog (speak [(self (ptr Dog))] (-> i64) (.age self)))
(def pet (Var :cell (primitive/alloc-static (dyn Speak))))

(defn fill [] (-> i64)
  (primitive/store! (.cell points) (ArrayList::new [Point] (malloc-allocator)))
  (for [i (range 0 10000)] (push! (.cell points) (Point :x i :y 1)))
  (primitive/store! (.cell pet) (primitive/make-dyn Speak (alloc/box! (malloc-allocator) Dog (Dog :age 3))))
  0)

(defn total [] (-> i64)
  (let [(mut t) 0]
    (for [i (range 0 (len (primitive/load (.cell points))))]
      (set! t (+ (load t) (.x (get (primitive/load (.cell points)) i)))))
    (+ (load t) (.x (.cell kept)))))

(defn heard [] (-> i64) (speak (primitive/load (.cell pet))))

(defn f [] (-> i64) 0)

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

POINT = ["(defstruct Point [(x i64) (y i64)])",
         "(defstruct Point [(x i64) (y i64) (z i64 :default 7)])"]
DOG = ["(defstruct Dog [(age i64)])",
       "(defstruct Dog [(age i64) (name i64 :default 7)])"]


def resident_kb(pid: int) -> int:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True)
    return int(out.stdout.strip())


def main() -> int:
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(APP)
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
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()), timeout=120)
            reply = client.eval("(fill)", ns="app")
            if reply.get("value") != "0":
                print(f"FAIL the program fills its values\n     {reply}")
                return 1
            want_total = sum(range(10000)) + 3

            def sent(code: str) -> bool:
                reply = client.eval(code, ns="app")
                if "eval-error" in reply.get("status", []):
                    print(f"FAIL an edit was refused\n     {code}\n     {reply.get('err', '')}")
                    return False
                return True

            kinds = [
                ("a function defined again", lambda i: f"(defn f [] (-> i64) {i})", None,
                 FUNCTION_BUDGET_KB),
                ("a struct laid out anew under a global and a list of 10000",
                 lambda i: POINT[i % 2], ("(total)", str(want_total)), TYPE_BUDGET_KB),
                ("a trait object's struct laid out anew", lambda i: DOG[i % 2], ("(heard)", "3"),
                 # the Dog the trait object points at, left where it was each time (ruling 7)
                 TYPE_BUDGET_KB + 16 / 1024),
            ]
            only = os.environ.get("SOAK_KINDS")
            if only:
                kinds = [kinds[int(k)] for k in only.split(",")]
            for what, edit, still, left in kinds:
                seen = []
                for i in range(EDITS):
                    if not sent(edit(i + 1)):
                        failures.append(what)
                        break
                    if i >= WARM:
                        seen.append(resident_kb(program.pid))
                else:
                    # The compiler's pool is compacted now and then, so what is
                    # resident rises and falls: the low points are compared,
                    # early and late in the run.
                    window = max(1, len(seen) // 5)
                    early = min(seen[:window])
                    late = min(seen[-window:])
                    per = (late - early) / (len(seen) - window)
                    budget = left
                    ok = per <= budget
                    print(("ok   " if ok else "FAIL ")
                          + f"{what}: {per:.1f} KB an edit past the warm-up "
                          + f"(lowest {early} KB early, {late} KB late, over {len(seen)} edits; "
                          + f"budget {budget:.0f} KB)")
                    if not ok:
                        failures.append(what)
                if still is not None:
                    reply = client.eval(still[0], ns="app")
                    if reply.get("value") != still[1]:
                        print(f"FAIL after them {still[0]} is {reply.get('value')!r}, not {still[1]}")
                        failures.append(what)
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"soak: {EDITS} edits of each kind, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
