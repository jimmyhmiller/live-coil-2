#!/usr/bin/env python3
"""A map that is empty when an edit lays the type of its keys out anew is one of its
keys as they are afterwards (research round 64, live-coil-2-bugs c7mnj8ib3sj). A map
with entries refuses such an edit, and an empty one lets it land: what the map kept of
its keys as they were, how large one is and room for entries of the size, would have
different keys count as one, or write past the room there is.

For a map never used, cleared, and with each entry removed; that a global holds, in a
struct, in a list, behind a pointer; whose keys grow, shrink, and hold the type; with
key operations of the program's own; and put into by the edit's own migration. (A
`coil.pmap` map made before the edit refuses it, empty or not.)

    tests/running/empty_maps.py [NAME…]         (compiler from $COIL, else `coil`)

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
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.alloc" :as alloc :use [malloc-allocator])
(import "coil.arraylist" :use *)
(import "coil.hashmap" :use *)
(import "coil.cc" :as cc)
(import "coil.var" :use [Var var-static])

(defstruct P [(a i64) (b i64)])
(defstruct Q [(p P) (n i64)])
(defstruct Frame [(n i64) (seen (HashMap P i64))])

(defn key-of [(i i64)] (-> P) (let [(mut p) (primitive/zeroed P)] (set! (.b p) i) (load p)))
(defn q-of [(i i64)] (-> Q) (Q :p (key-of i) :n 0))
(defn by-a [(k (ptr P)) (n i64)] (-> i64) (+ (* 31 (.a k)) (.b k)))
(defn same-p [(x (ptr P)) (y (ptr P)) (n i64)] (-> bool) (and (= (.a x) (.a y)) (= (.b x) (.b y))))
(defn no-op [] (-> (fnptr (cc/C) [(ptr (dyn alloc/Allocator)) (ptr P)] i64)) (primitive/zeroed (fnptr (cc/C) [(ptr (dyn alloc/Allocator)) (ptr P)] i64)))
(def own-ops (Var :cell (primitive/alloc-static (KeyOps P))))

(def direct (Var :cell (primitive/alloc-static (HashMap P i64))))
(def holds (Var :cell (primitive/alloc-static (HashMap Q i64))))
(def frame (Var :cell (primitive/alloc-static Frame)))
(def many (Var :cell (primitive/alloc-static (ArrayList (HashMap P i64)))))
(def far (Var :cell (primitive/alloc-static (ptr (HashMap P i64)))))
(def own (Var :cell (primitive/alloc-static (HashMap P i64))))
(def values (Var :cell (primitive/alloc-static (HashMap P P))))

(defn make! [] (-> i64)
  (let [a (malloc-allocator)]
    (primitive/store! (.cell direct) (HashMap::new-scalar [P i64] a))
    (primitive/store! (.cell values) (HashMap::new-scalar [P P] a))
    (primitive/store! (.cell holds) (HashMap::new-scalar [Q i64] a))
    (primitive/store! (.cell frame) (Frame :n 3 :seen (HashMap::new-scalar [P i64] a)))
    (primitive/store! (.cell many) (ArrayList::new [(HashMap P i64)] a))
    (push! (.cell many) (HashMap::new-scalar [P i64] a))
    (push! (.cell many) (HashMap::new-scalar [P i64] a))
    (primitive/store! (.cell far) (alloc/box! a (HashMap P i64) (HashMap::new-scalar [P i64] a)))
    (primitive/store! (.cell own-ops)
                      (KeyOps [P] :hash (primitive/fnptr-of by-a) :eq (primitive/fnptr-of same-p)
                                  :size (primitive/cast i64 (primitive/sizeof P)) :copy (no-op) :free (no-op) :owns 0))
    (primitive/store! (.cell own) (HashMap::new [P i64] a (.cell own-ops)))
    0))

(defn fill! [(m (ptr (HashMap P i64)))] (-> i64) (for [i 0 200] (set! m (key-of i) i)) (len (load m)))
(defn found [(m (ptr (HashMap P i64)))] (-> i64)
  (let [(mut t) 0] (for [i 0 200] (match (get m (key-of i)) (Some [v] (when (= v i) (set! t (+ (load t) 1)) 0)) (None [] 0))) (load t)))
(defn fill-q! [] (-> i64) (for [i 0 200] (set! (.cell holds) (q-of i) i)) (len (load (.cell holds))))
(defn found-q [] (-> i64)
  (let [(mut t) 0] (for [i 0 200] (match (get (.cell holds) (q-of i)) (Some [v] (when (= v i) (set! t (+ (load t) 1)) 0)) (None [] 0))) (load t)))
(defn fill-v! [] (-> i64) (for [i 0 200] (set! (.cell values) (key-of i) (key-of (+ i 1)))) (len (load (.cell values))))
(defn found-v [] (-> i64)
  (let [(mut t) 0] (for [i 0 200] (match (get (.cell values) (key-of i)) (Some [v] (when (= (.b v) (+ i 1)) (set! t (+ (load t) 1)) 0)) (None [] 0))) (load t)))
(defn empty! [(m (ptr (HashMap P i64)))] (-> i64) (for [i 0 200] (remove! m (key-of i))) (len (load m)))

(defn* main [] (-> i64)
  (make!)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

IN_FRONT = "(defstruct P [(c i64 :default 5) (a i64) (b i64)])"
LARGE = "(defstruct P [(a i64) (more (array i64 20) :default (zeroed (array i64 20))) (b i64)])"
SMALLER = "(defstruct P [(b i64)])"
SWAPPED = "(defstruct P [(b i64) (a i64)])"
MAPS = {
    "a global's": "(.cell direct)",
    "a struct's": "(primitive/field (.cell frame) seen)",
    "a list's": "(elem (.cell many) 1)",
    "behind a pointer": "(primitive/load (.cell far))",
    "of keys with operations of their own": "(.cell own)",
}


def main() -> int:
    failures = []
    chosen = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0", MallocScribble="1", MallocGuardEdges="1")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1

        def run(what: str, steps) -> None:
            if chosen and not any(c in what for c in chosen):
                return
            (work / ".nrepl-port").unlink(missing_ok=True)
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wrong, code = [], ""
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=120)
                for code, wanted in steps:
                    r = client.eval(code, ns="app")
                    said = r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
                    if not (said == wanted if isinstance(wanted, str) else all(w in said for w in wanted)):
                        wrong.append((code, wanted, said[:700]))
                client.close()
            except (OSError, EOFError) as error:
                wrong.append((repr(error), program.poll(), code))
            finally:
                program.kill()
                program.wait()
            print(("FAIL " if wrong else "ok   ") + what, flush=True)
            if wrong:
                for w in wrong[:3]:
                    print(f"     {w}")
                failures.append(what)

        shapes = {"with a field in front": IN_FRONT, "grown large": LARGE, "with its fields changed about": SWAPPED}
        for where, m in MAPS.items():
            for shape, form in shapes.items():
                run(f"{where}, never used, P {shape}", [(form, ["(changed P)"]), (f"(fill! {m})", "200"), (f"(found {m})", "200")])
                run(f"{where}, cleared, P {shape}", [
                    (f"(fill! {m})", "200"), (f"(do (clear! {m}) 0)", "0"), (form, ["(changed P)"]), (f"(fill! {m})", "200"), (f"(found {m})", "200")])
            run(f"{where}, each entry removed, P grown, and put back", [
                (f"(fill! {m})", "200"), (f"(empty! {m})", "0"), (IN_FRONT, ["(changed P)"]), (f"(fill! {m})", "200"), (f"(found {m})", "200"),
                (f"(empty! {m})", "0"), ("(defstruct P [(a i64) (b i64)])", ["(changed P)"]), (f"(fill! {m})", "200"), (f"(found {m})", "200")])
            run(f"{where}, with entries: refused, and as it was", [
                (f"(fill! {m})", "200"), (IN_FRONT, ["needs-migration"]), (f"(found {m})", "200"), (f"(empty! {m})", "0"),
                (f"(fill! {m})", "200"), (f"(found {m})", "200")])
        run("P made smaller", [
            (SMALLER + "\n(defn by-a [(k (ptr P)) (n i64)] (-> i64) (.b k))\n(defn same-p [(x (ptr P)) (y (ptr P)) (n i64)] (-> bool) (= (.b x) (.b y)))",
             ["(changed P)"]), *[s for m in MAPS.values() for s in ((f"(fill! {m})", "200"), (f"(found {m})", "200"))]])
        run("keys that hold the type", [
            ("(fill-q!)", "200"), ("(do (clear! (.cell holds)) 0)", "0"), (IN_FRONT, ["(changed P)"]), ("(fill-q!)", "200"), ("(found-q)", "200")])
        run("values of the type too", [
            ("(fill-v!)", "200"), ("(do (clear! (.cell values)) 0)", "0"), (LARGE, ["(changed P)"]), ("(fill-v!)", "200"), ("(found-v)", "200")])
        run("put into by the edit's migration", [
            ("(fill! (.cell direct))", "200"), ("(do (clear! (.cell direct)) 0)", "0"),
            (LARGE + "\n(live/migrate (fill! (.cell direct)))", ["(changed P)", "(migrated)"]), ("(found (.cell direct))", "200")])

    print(f"empty maps: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
