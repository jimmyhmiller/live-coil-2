#!/usr/bin/env python3
"""A struct or a sum is laid out anew in a program with a trait whose methods name it in
their signatures (research round 69, live-coil-2-bugs c7vyni0dpuq): the trait, its impls
and its objects are declared again with it, as it is written, and the program goes on.

Methods that take it behind a pointer, by value, in a slice and an option, and answer it;
called of a value, through a generic bounded by the trait, and of trait objects held in a
global, a list and a struct. The type in the trait's module and in another; laid out
anew alone, again, and back, by eval and by a save, with the trait, an impl, or a user of
it edited in the same edit.

    tests/running/trait_types.py [NAME…]         (compiler from $COIL, else `coil`)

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

SHAPES = """(module shapes)
(defstruct P [(a i64) (b i64)])
(defsum S (One [(n i64)]) (None-of-it))
"""
APP = """(module app)
(import "live")
(import "live.nrepl")
(import "shapes" :use [P S One None-of-it])
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.alloc" :use [malloc-allocator])
(import "coil.arraylist" :use *)
(import "coil.var" :use [Var var-static])

(deftrait Speak [Self]
  (near [(self (ptr Self)) (p (ptr P))] (-> i64))
  (whole [(self (ptr Self)) (p P)] (-> i64))
  (maybe [(self (ptr Self)) (p (Option P))] (-> i64))
  (made [(self (ptr Self)) (n i64)] (-> P))
  (of-sum [(self (ptr Self)) (s (ptr S))] (-> i64))
  (plain [(self (ptr Self))] (-> i64)))
(defstruct Dog [(age i64)])
(impl Speak Dog
  (near [(self (ptr Dog)) (p (ptr P))] (-> i64) (+ (.age self) (+ (* 10 (.a p)) (.b p))))
  (whole [(self (ptr Dog)) (p P)] (-> i64) (+ (.age self) (+ (* 10 (.a p)) (.b p))))
  (maybe [(self (ptr Dog)) (p (Option P))] (-> i64) (match p (Some [q] (+ (* 10 (.a q)) (.b q))) (None [] -1)))
  (made [(self (ptr Dog)) (n i64)] (-> P) (P :a n :b (.age self)))
  (of-sum [(self (ptr Dog)) (s (ptr S))] (-> i64) (match (primitive/load s) (One [n] (+ n (.age self))) (_ -1)))
  (plain [(self (ptr Dog))] (-> i64) (.age self)))
(defstruct Kennel [(n i64) (pet (dyn Speak))])
(def p (var-static P (P :a 3 :b 4)))
(def s (var-static S (One :n 60)))
(def dog (var-static Dog (Dog :age 100)))
(def pet (Var :cell (primitive/alloc-static (dyn Speak))))
(def pets (Var :cell (primitive/alloc-static (ArrayList (dyn Speak)))))
(def kennel (Var :cell (primitive/alloc-static Kennel)))
(defn setup! [] (-> i64)
  (primitive/store! (.cell pet) (.cell dog))
  (primitive/store! (.cell pets) (ArrayList::new [(dyn Speak)] (malloc-allocator)))
  (push! (.cell pets) (.cell dog))
  (primitive/store! (primitive/field (.cell kennel) pet) (.cell dog))
  0)
(defn all [(T Speak)] [(x (ptr T))] (-> i64)
  (let [c (primitive/alloc-static i64) m (made x 7)]
    (primitive/store! c (+ (primitive/load c) 1))
    (+ (+ (+ (near x (.cell p)) (whole x (primitive/load (.cell p)))) (+ (maybe x (Some (primitive/load (.cell p)))) (of-sum x (.cell s))))
       (+ (* 1000 (+ (.a m) (.b m))) (+ (plain x) (* 1000000 (primitive/load c)))))))
(defn of-object [(x (dyn Speak))] (-> i64)
  (let [m (made x 7)]
    (+ (+ (+ (near x (.cell p)) (whole x (primitive/load (.cell p)))) (+ (maybe x (Some (primitive/load (.cell p)))) (of-sum x (.cell s))))
       (+ (* 1000 (+ (.a m) (.b m))) (plain x)))))
(defn by-generic [] (-> i64) (all (.cell dog)))
(defn by-object [] (-> i64) (of-object (primitive/load (.cell pet))))
(defn by-list [] (-> i64) (of-object (get (.cell pets) 0)))
(defn by-struct [] (-> i64) (of-object (primitive/load (primitive/field (.cell kennel) pet))))

(defn* main [] (-> i64)
  (setup!)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""
P = "(defstruct P [(a i64) (b i64)])"
P_MORE = "(defstruct P [(z i64 :default 9) (a i64) (b i64)])"
P_AGAIN = "(defstruct P [(b i64) (y i64 :default 8) (z i64 :default 9) (a i64)])"
S = "(defsum S (One [(n i64)]) (None-of-it))"
S_MORE = "(defsum S (None-of-it) (Two [(x i64) (y i64)]) (One [(n i64)]))"
# near 134, whole 134, maybe 34, of-sum 160, made 107, plain 100
SAID = 134 + 134 + 34 + 160 + 107000 + 100


def main() -> int:
    failures = []
    chosen = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP)
        (work / "shapes.coil").write_text(SHAPES)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1

        def run(what: str, steps) -> None:
            """Each step `(CODE, NS, WANTED)`, `("save", FILE, OLD, NEW, WANTED)`, or a
            number, what each way to the methods says now."""
            if chosen and not any(c in what for c in chosen):
                return
            (work / "app.coil").write_text(APP)
            (work / "shapes.coil").write_text(SHAPES)
            (work / ".nrepl-port").unlink(missing_ok=True)
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wrong, code, called = [], "", 0
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=60)

                def ask(code: str, ns: str) -> str:
                    r = client.eval(code, ns=ns, seconds=60)
                    return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
                for step in steps:
                    if isinstance(step, int):
                        called += 1
                        for code, want in (("(by-generic)", step + 1000000 * called), ("(by-object)", step), ("(by-list)", step), ("(by-struct)", step)):
                            said = ask(code, "app")
                            if said != str(want):
                                wrong.append((code, want, said[:300]))
                        continue
                    if step[0] == "save":
                        _, file, old, new, wanted = step
                        text = (work / file).read_text()
                        assert old in text, old
                        (work / file).write_text(text.replace(old, new))
                        code, said = f"a save of {new[:60]}", client.request(op="sync", seconds=60).get("value", "")
                    else:
                        code, ns, wanted = step
                        said = ask(code, ns)
                    if not all(w in said for w in wanted):
                        wrong.append((code[:120], wanted, said[:500]))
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

        changed = ["(changed P)"]
        run("a struct, again, and back", [SAID, (P_MORE, "shapes", changed), SAID, (P_AGAIN, "shapes", changed), SAID, (P, "shapes", changed), SAID])
        run("a struct, again, and back, by saves", [
            SAID, ("save", "shapes.coil", P, P_MORE, changed), SAID, ("save", "shapes.coil", P_MORE, P_AGAIN, changed), SAID,
            ("save", "shapes.coil", P_AGAIN, P, changed), SAID])
        run("a sum", [SAID, (S_MORE, "shapes", ["(changed S)"]), SAID, (S + "\n(live/becomes S Two (None-of-it))", "shapes", ["(changed S)"]), SAID])
        run("both at once", [SAID, (P_MORE + "\n" + S_MORE, "shapes", ["(changed P)", "(changed S)"]), SAID])
        run("the struct the trait is of, after", [
            SAID, (P_MORE, "shapes", changed), ("(defstruct Dog [(tag i64 :default 5) (age i64)])", "app", ["(changed Dog)"]), SAID])
        trait = APP[APP.index("(deftrait Speak"):APP.index("(defstruct Dog")]
        impl = APP[APP.index("(impl Speak Dog"):APP.index("(defstruct Kennel")]
        more = trait.rstrip()[:-1] + "\n  (extra [(self (ptr Self)) (p (ptr P))] (-> i64)))"
        more_impl = impl.rstrip()[:-1] + "\n  (extra [(self (ptr Dog)) (p (ptr P))] (-> i64) (.b p)))"
        both = f"(module shapes)\n{P_MORE}\n(module app)\n{more}\n{more_impl}"
        run("with a method the trait gains", [SAID, (both, "app", ["(changed P)", "(changed Speak)"]), SAID, ("(extra (.cell dog) (.cell p))", "app", ["4"])])
        run("a method the trait gains after it", [SAID, (P_MORE, "shapes", changed), (more + "\n" + more_impl, "app", ["(changed Speak)"]), SAID,
                                                  ("(extra (.cell dog) (.cell p))", "app", ["4"])])
        other = impl.replace("(plain [(self (ptr Dog))] (-> i64) (.age self))", "(plain [(self (ptr Dog))] (-> i64) (+ 1 (.age self)))")
        run("with an impl edited", [SAID, (f"(module shapes)\n{P_MORE}\n(module app)\n{other}", "app", changed), SAID + 1])
        run("with what calls them edited", [
            SAID, (f"(module shapes)\n{P_MORE}\n(module app)\n(defn by-object [] (-> i64) (+ 0 (of-object (primitive/load (.cell pet)))))", "app", changed), SAID])

    print(f"trait types: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
