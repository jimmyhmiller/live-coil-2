#!/usr/bin/env python3
"""Values that own something, whose type has `Drop`, are the program's across edits as
any others are: live looks at them, lays them out anew and moves them, and drops none
(research round 67). The program counts what is dropped, and what a value that was
dropped, or moved out twice, would say of itself.

Owners a plain `def` holds, itself, in an option and in a struct; in a `Var`, a list, a
map's values and an array. Functions are edited, each global defined again, a type laid
out anew that is the owner's, or holds it, or is another; and a global is shown at the
prompt by its name.

    tests/running/owners.py [NAME…]         (compiler from $COIL, else `coil`)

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
(import "coil.alloc" :use [malloc-allocator])
(import "coil.arraylist" :use *)
(import "coil.hashmap" :use *)
(import "coil.var" :use [Var var-static])

(def drops (var-static i64 0))
(def last-dropped (var-static i64 0))
(defstruct D [(id i64)])
(derive Eq Hash D)
(impl Drop D (drop [(self (mut D))] (-> void) (do (set drops (+ (get drops) 1)) (set last-dropped (.id self)) (set! (.id self) -1))))
(defstruct W [(n i64) (d D)])
(defstruct Other [(x i64)])
PLAIN
(def cell (Var :cell (primitive/alloc-static D)))
(def many (Var :cell (primitive/alloc-static (ArrayList D))))
(def named (Var :cell (primitive/alloc-static (HashMap i64 D))))
(def four (Var :cell (primitive/alloc-static (array D 4))))
(def maybe (Var :cell (primitive/alloc-static (Option D))))
(def wrap (Var :cell (primitive/alloc-static W)))
(def other (var-static Other (Other :x 5)))
(def keyed (Var :cell (primitive/alloc-static (HashMap D i64))))
(defn key! [] (-> i64)
  (primitive/store! (.cell keyed) (HashMap::new [D i64] (malloc-allocator)))
  (set! (.cell keyed) (D :id 70) 7)
  0)
(defn keyed-sum [] (-> i64)
  (let [(mut t) 0 m (.cell keyed)]
    (for [i (range 0 (primitive/load (primitive/field m cap)))]
      (let [e (primitive/index (primitive/load (primitive/field m slots)) i)]
        (when (= (primitive/load (primitive/field e state)) 1)
          (set! t (+ (load t) (+ (.id (primitive/field e key)) (primitive/load (primitive/field e val)))))
          0)))
    (load t)))

(defn id-of [(d (ref D))] (-> i64) (.id d))
(defn make! [] (-> i64)
  (primitive/store! (.cell cell) (D :id 1))
  (primitive/store! (.cell many) (ArrayList::new [D] (malloc-allocator)))
  (for [i (range 0 5)] (push! (.cell many) (D :id (+ 10 i))))
  (primitive/store! (.cell named) (HashMap::new [i64 D] (malloc-allocator)))
  (for [i (range 0 5)] (set! (.cell named) i (D :id (+ 20 i))))
  (for [i (range 0 4)] (primitive/store! (primitive/index (.cell four) i) (D :id (+ 30 i))))
  (primitive/store! (.cell maybe) (Some (D :id 40)))
  (primitive/store! (.cell wrap) (W :n 3 :d (D :id 50)))
  0)
(defn list-sum [] (-> i64) (let [(mut t) 0] (for [i (range 0 (len (.cell many)))] (set! t (+ (load t) (.id (elem (.cell many) i))))) (load t)))
(defn map-sum [] (-> i64)
  (let [(mut t) 0] (for [i (range 0 5)] (match (get-ptr (.cell named) i) (Some [p] (do (set! t (+ (load t) (.id p))) 0)) (None [] 0))) (load t)))
(defn array-sum [] (-> i64) (let [(mut t) 0] (for [i (range 0 4)] (set! t (+ (load t) (.id (primitive/index (.cell four) i))))) (load t)))
(defn id-in [(o (ref (Option D)))] (-> i64) (match o (Some [d] (.id d)) (None [] -5)))
(defn maybe-id [] (-> i64) (id-in (.cell maybe)))
USES

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""
PLAIN = """(def held (D :id 60))
(def some (Some (D :id 61)))
(def inside (W :n 4 :d (D :id 62)))"""
USES = """(defn plain-sum [] (-> i64) (+ (+ (id-of held) (id-of (primitive/field inside d))) (match some (Some [d] (.id d)) (None [] -5))))"""


def main() -> int:
    failures = []
    chosen = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP.replace("PLAIN", PLAIN).replace("USES", USES))
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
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
                        wrong.append((code[:100], wanted, said[:500]))
                client.close()
            except (OSError, EOFError) as error:
                wrong.append((repr(error), program.poll(), code))
            finally:
                program.kill()
                program.wait()
            print(("FAIL " if wrong else "ok   ") + what, flush=True)
            if wrong:
                for w in wrong[:4]:
                    print(f"     {w}")
                failures.append(what)

        asks = [("(plain-sum)", "183"), ("(.id (.cell cell))", "1"), ("(list-sum)", "60"), ("(map-sum)", "110"),
                ("(array-sum)", "126"), ("(maybe-id)", "40"), ("(.id (primitive/field (.cell wrap) d))", "50")]
        none = [("(get drops)", "0")]
        start = [("(make!)", "0"), *asks, *none]
        run("as it is", start + asks + none)
        run("functions edited", start + [
            ("(defn id-of [(d (ref D))] (-> i64) (+ 0 (.id d)))", ["(redefined id-of)"]),
            ("(defn list-sum [] (-> i64) (let [(mut t) 0] (for [i (range 0 5)] (set! t (+ (load t) (.id (elem (.cell many) i))))) (load t)))", ["(redefined list-sum)"]), *asks, *none])
        d_more = "(defstruct D [(z i64 :default 7) (id i64)])"
        run("the owner laid out anew", start + [(d_more, ["(changed D)"]), *none, *asks, *none, ("(.z (.cell cell))", "7"), ("(.z (elem (.cell many) 3))", "7"),
                                                ("(defstruct D [(id i64)])", ["(changed D)"]), *none, *asks, *none])
        run("what holds it laid out anew", start + [("(defstruct W [(d D) (n i64) (m i64 :default 8)])", ["(changed W)"]), *none, *asks, *none, ("(.n (.cell wrap))", "3")])
        run("another laid out anew", start + [("(defstruct Other [(y i64 :default 1) (x i64)])", ["(changed Other)"]), *none, *asks, *none])
        run("a global defined again", start + [("(def other (var-static Other (Other :x 6)))", ["(redefined other)"]), *none, *asks, *none,
                                               ("(def cell (Var :cell (primitive/alloc-static D (D :id 99))))", ["(redefined cell)"]), *none, *asks, *none])
        run("a plain def of one defined again", start + [("(def held (D :id 70))", ["(redefined held)"]), *none, ("(plain-sum)", "193"), *none])
        run("a plain def of one deleted", start + [("(live/delete held)", ["(deleted held)"]), *none, ("(list-sum)", "60"), *none])
        run("a new global of one", start + [("(def fresh (D :id 80))", "()"), ("(id-of fresh)", "80"), *none, (d_more, ["(changed D)"]), ("(id-of fresh)", "80"), *none])
        # one that goes is dropped once, by the program
        run("one taken out by the program", start + [
            (d_more, ["(changed D)"]), ("(do (pop! (.cell many)) 0)", "0"), ("(get drops)", "1"), ("(get last-dropped)", "14"), ("(list-sum)", "46"),
            ("(do (remove! (.cell named) 2) 0)", "0"), ("(get drops)", "2"), ("(get last-dropped)", "22")])
        # a map keyed by one: its entries are not built again, so the edit is refused with
        # live's reason, and an empty one is laid out anew; neither drops the program's key
        run("an owner as a map's key", [
            ("(key!)", "0"), ("(keyed-sum)", "77"), *none, (d_more, ["whose keys are of app.D, which the edit lays out anew"]), *none, ("(keyed-sum)", "77"),
            ("(do (clear! (.cell keyed)) 0)", "0"), ("(get drops)", "1"), (d_more, ["(changed D)"]), ("(get drops)", "1"),
            ("(key!)", "0"), ("(keyed-sum)", "77")])
        run("shown through a pointer, and a list of them", start + [
            ("(.cell cell)", ["1"]), *none, ("(.cell wrap)", ["50"]), *none, ("(.cell many)", ["14"]), *none, ("(.cell maybe)", ["40"]), *none,
            ("(.cell four)", ["(ptr (array app.D 4))"]), *none, ("many", []), ("named", []), *none, *asks])
        run("a field of one at the prompt", start + [("(.d inside)", ["62"]), ("(.n inside)", "4"), *none, *asks])
        run("shown at the prompt", start + [("held", ["60"]), ("some", ["61"]), ("inside", ["62"]), *none, ("(D :id 90)", ["90"]), ("(get drops)", "1"), *asks])

    print(f"owners: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
