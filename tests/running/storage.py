#!/usr/bin/env python3
"""A live function's own storage, `(primitive/alloc-static …)`, is the same storage
however the function asks for it and however often its body is edited (research
round 64, live-coil-2-bugs c7lxycijaeq):

- with what it starts with, written by a macro, `var-static`, a method's, a
  generic function's or generic impl's, one for each instance: an edit to the body
  leaves what it holds, and a pointer taken before the edit goes on reaching it;
- which is which is told by the name it is bound to and its type, not its place;
  where live cannot tell, or its type changed, the reply says it starts anew;
- it is built again as its type is laid out anew, as a global is, and what points
  into it is made to point where it is now. A generic's is not: the edit is refused
  for storage of the type itself, of an argument of an instance, and of what holds
  one, and for no other; one that says it is not read again starts it anew;
- what it starts with no longer being of its type pauses the function, and once
  that is put right it has what it held.

    tests/running/storage.py         (compiler from $COIL, else `coil`)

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

LIB = """(module lib)
(import "coil.primitive" :as primitive)
(defstruct Mark [(m i64)])
(defn own-cell [(t Code)] (-> Code) `(primitive/alloc-static ~t))
(defn marked [] (-> Code) `(primitive/alloc-static Mark (Mark :m 5)))
(defn by-gensym [(n Code)] (-> Code) (let [g (primitive/gensym)] `(let [~g (primitive/alloc-static i64 ~n)] (primitive/store! ~g (+ (primitive/load ~g) 1)) (primitive/load ~g))))
(defn by-fresh [(n Code)] (-> Code) (let [g (primitive/fresh-identifier "kept")] `(let [~g (primitive/alloc-static i64 ~n)] (primitive/store! ~g (+ (primitive/load ~g) 1)) (primitive/load ~g))))
(defn counted [(n Code)] (-> Code) `(let [c (primitive/alloc-static i64 ~n)] (primitive/store! c (+ (primitive/load c) 1)) (primitive/load c)))
"""

HEAD = """(module app)
(import "live")
(import "live.nrepl")
(import "lib" :use *)
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.cc" :as cc)
(import "coil.var" :use [Var var-static])
(defn add! [(p (ptr i64)) (n i64)] (-> i64) (primitive/store! p (+ (primitive/load p) n)) (primitive/load p))
"""

MAIN = """
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (live/steady 0)
    (match (time/Duration::millis 10)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

P = "(defstruct P [(a i64) (b i64)])"
P_MORE = "(defstruct P [(z i64 :default 77) (a i64) (b i64)])"
P_SWAPPED = "(defstruct P [(b i64) (a i64)])"


def main() -> int:
    failures = []
    chosen = sys.argv[1:]

    def run(what: str, program_text: str, steps) -> None:
        """STEPS of the program: each `(CODE, WANTED)`, the reply exactly; `(CODE,
        [WANTED…])`, with each in the reply, or not in it when it begins with `-`;
        `("save", OLD, NEW, [WANTED…])`, a save of the file and a sync."""
        if chosen and not any(c in what for c in chosen):
            return

        def check(said: str, ok: bool, seen) -> None:
            print(("ok   " if ok else "FAIL ") + what + ": " + said, flush=True)
            if not ok:
                print(f"     got {str(seen)[-1500:]!r}")
                failures.append(what)

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            app = work / "app.coil"
            text = HEAD + program_text + MAIN
            app.write_text(text)
            (work / "lib.coil").write_text(LIB)
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
            build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            if build.returncode != 0:
                check("builds", False, build.stdout + build.stderr)
                return
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=120)
                for step in steps:
                    if step[0] == "save":
                        _, old, new, wanted = step
                        assert old in text, old
                        text = text.replace(old, new)
                        app.write_text(text)
                        said = client.request(op="sync").get("value", "")
                        shown = f"a save of {new[:50]!r}"
                    else:
                        shown, wanted = step
                        r = client.eval(shown, ns="app")
                        said = r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
                    if isinstance(wanted, str):
                        ok = said == wanted
                    else:
                        ok = all((w[1:] not in said) if w.startswith("-") else (w in said) for w in wanted)
                    check(f"{shown[:70]} answers {wanted}", ok, said)
                client.close()
            except (OSError, EOFError) as error:
                check("the program goes on", False, (repr(error), program.poll()))
            finally:
                program.kill()
                program.wait()

    # every way to ask for it, its body edited twice, by eval and by a save
    kinds = {
        "plain": ("(defn plain [] (-> (ptr i64)) %s (primitive/alloc-static i64))", "(plain)", 0),
        "init": ("(defn init [] (-> (ptr i64)) %s (primitive/alloc-static i64 100))", "(init)", 100),
        "bymacro": ("(defn bymacro [] (-> (ptr i64)) %s (own-cell i64))", "(bymacro)", 0),
        "byvar": ("(defn byvar [] (-> (ptr i64)) %s (.cell (var-static i64 7)))", "(byvar)", 7),
        "generic": ("(defn generic [T] [] (-> (ptr T)) %s (primitive/alloc-static T))", "(generic [i64])", 0),
        "marked-cell": ("(defn marked-cell [] (-> (ptr i64)) %s (primitive/field (marked) m))", "(marked-cell)", 5),
        "seven": ("(defn seven [T] [(of T)] (-> (ptr i64)) %s (primitive/alloc-static i64 7))", "(seven 1.5)", 7),
    }
    held = "\n".join(form % "0" for form, _, _ in kinds.values()) + """
(defstruct H [(n i64)])
(impl H (kept [(self (ptr H))] (-> (ptr i64)) 0 (primitive/alloc-static i64 30)))
(defstruct G [T] [(v T)])
(impl [T] (G T) (kept [(self (ptr (G T)))] (-> (ptr i64)) 0 (primitive/alloc-static i64 40)))
(def h (var-static H (H :n 1)))
(def gi (var-static (G i64) (G :v 1)))
(def gf (var-static (G f64) (G :v 1.5)))
(def early (var-static (array (ptr i64) 12) (zeroed (array (ptr i64) 12))))
(defn early! [(i i64) (p (ptr i64))] (-> i64) (primitive/store! (primitive/index (.cell early) i) p) 0)
(defn early-of [(i i64)] (-> i64) (primitive/load (primitive/load (primitive/index (.cell early) i))))
"""
    calls = [(call, starts) for _, call, starts in kinds.values()]
    calls += [("(kept (.cell h))", 30), ("(kept (.cell gi))", 40), ("(kept (.cell gf))", 40)]
    steps = []
    now = [starts for _, starts in calls]

    def use(i: int, n: int):
        now[i] += n
        return (f"(add! {calls[i][0]} {n})", str(now[i]))
    for i, (call, _) in enumerate(calls):
        steps += [(f"(early! {i} {call})", "0"), use(i, i + 1)]
    for form in ("1", "2"):
        for name, (text, _, _) in kinds.items():
            steps.append((text % form, [f"(redefined {name})", "-reset"]))
        steps.append((f"(impl H (kept [(self (ptr H))] (-> (ptr i64)) {form} (primitive/alloc-static i64 30)))", ["-reset"]))
        steps.append((f"(impl [T] (G T) (kept [(self (ptr (G T)))] (-> (ptr i64)) {form} (primitive/alloc-static i64 40)))", ["-reset"]))
        for i in range(len(calls)):
            steps += [use(i, 1), (f"(early-of {i})", str(now[i]))]
    run("a body edited", held, steps)
    run("a body saved", held, [
        ("(add! (init) 1)", "101"), ("(add! (generic [i64]) 1)", "1"), ("(add! (byvar) 1)", "8"),
        ("save", "(-> (ptr i64)) 0 (primitive/alloc-static i64 100)", "(-> (ptr i64)) 1 (primitive/alloc-static i64 100)", ["(redefined init)"]),
        ("save", "(-> (ptr T)) 0", "(-> (ptr T)) 1", ["(redefined generic)"]),
        ("save", "(-> (ptr i64)) 0 (.cell", "(-> (ptr i64)) 1 (.cell", ["(redefined byvar)"]),
        ("(add! (init) 1)", "102"), ("(add! (generic [i64]) 1)", "2"), ("(add! (byvar) 1)", "9")])

    # which is which
    run("told by name", """
(defn hits [] (-> i64) (let [n (primitive/alloc-static i64)] (add! n 1)))
(defn pair [] (-> i64) (let [a (primitive/alloc-static i64 10) b (primitive/alloc-static i64 20)] (add! a 1) (add! b 1) (+ (* 1000 (primitive/load a)) (primitive/load b))))
(defn tail [] (-> (ptr i64)) (primitive/alloc-static i64))
(defn twice [] (-> i64) (+ (counted 0) (* 1000 (counted 500))))
(defn changes [] (-> i64) (let [n (primitive/alloc-static i64)] (add! n 5)))
(defn generated [] (-> i64) (+ (by-gensym 10) (* 1000 (by-fresh 20))))
(defn one-arm [(x bool)] (-> (ptr i64)) (if x (primitive/alloc-static i64) (primitive/alloc-static i64)))
""", [
        ("(hits)", "1"), ("(hits)", "2"),
        ("(defn hits [] (-> i64) (let [size (primitive/alloc-static i64 64) n (primitive/alloc-static i64)] (add! n 1) (+ (* 100 (primitive/load size)) (primitive/load n))))",
         ["(redefined hits)", "-reset"]),
        ("(hits)", "6403"),
        # another name, as many of them
        ("(defn hits [] (-> i64) (let [size (primitive/alloc-static i64 64) count (primitive/alloc-static i64)] (add! count 1) (+ (* 100 (primitive/load size)) (primitive/load count))))",
         ["(redefined hits)", "-reset", "(carried hits", "`count` has what `n` had"]),
        ("(hits)", "6404"),
        # taken out, and put back
        ("(defn hits [] (-> i64) 0)", ["(redefined hits)", "-reset"]), ("(hits)", "0"),
        ("(defn hits [] (-> i64) (let [count (primitive/alloc-static i64)] (add! count 1)))",
         ["-reset", "(carried hits", "`count` has what it had before an edit took it out"]), ("(hits)", "5"),
        # defined again as it is, nothing is said
        ("(defn hits [] (-> i64) (let [count (primitive/alloc-static i64)] (add! count 1)))", "((redefined hits))"), ("(hits)", "6"),
        # in another order
        ("(pair)", "11021"),
        ("(defn pair [] (-> i64) (let [b (primitive/alloc-static i64 20) a (primitive/alloc-static i64 10)] (add! a 1) (add! b 1) (+ (* 1000 (primitive/load a)) (primitive/load b))))",
         ["(redefined pair)", "-reset"]),
        ("(pair)", "12022"),
        # the one bound to no name
        ("(add! (tail) 9)", "9"),
        ("(defn tail [] (-> (ptr i64)) (let [first (primitive/alloc-static i64)] (add! first 1)) (primitive/alloc-static i64))", ["-reset"]),
        ("(add! (tail) 1)", "10"),
        # two of a macro's, each bound as the macro binds it
        ("(twice)", "501001"), ("(defn twice [] (-> i64) (+ (+ 0 (counted 0)) (* 1000 (counted 500))))", ["-reset"]), ("(twice)", "502002"),
        # a macro's, bound to a name it makes anew each time
        ("(generated)", "21011"), ("(defn generated [] (-> i64) (+ (+ 0 (by-gensym 10)) (* 1000 (by-fresh 20))))", "((redefined generated))"), ("(generated)", "22012"),
        ("(defn generated [] (-> i64) (+ (+ 1 (by-gensym 10)) (* 1000 (by-fresh 20))))", "((redefined generated))"), ("(generated)", "23014"),
        # its type changed
        ("(changes)", "5"),
        ("(defn changes [] (-> i64) (let [n (primitive/alloc-static f64 0.5)] (primitive/store! n (* (primitive/load n) 2.0)) (primitive/cast i64 (primitive/load n))))",
         ["(redefined changes)", "(reset changes", "its type changed"]),
        ("(changes)", "1"),
        # and the type it had, again
        ("(defn changes [] (-> i64) (let [n (primitive/alloc-static i64)] (add! n 5)))",
         ["(redefined changes)", "(carried changes", "`n` has what it had before an edit took it out"]),
        ("(changes)", "10"),
        # which it was cannot be told
        ("(add! (one-arm true) 3)", "3"), ("(add! (one-arm false) 4)", "4"),
        ("(defn one-arm [(x bool)] (-> (ptr i64)) (primitive/alloc-static i64))", ["(redefined one-arm)", "(reset one-arm", "cannot tell"]),
        ("(add! (one-arm true) 1)", "1")])

    run("what it starts with is no edit to it", "(defn start [] (-> (ptr i64)) (primitive/alloc-static i64 100))", [
        ("(add! (start) 1)", "101"),
        ("(defn start [] (-> (ptr i64)) (primitive/alloc-static i64 500))", ["(redefined start)", "-reset"]),
        ("(add! (start) 1)", "102"),
        ("(live/delete start)", ["(deleted start)"]),
        ("(defn start [] (-> (ptr i64)) (primitive/alloc-static i64 500))", ["(defined start)"]),
        ("(add! (start) 1)", "103")])

    # laid out anew
    laid = P + """
(defstruct Box [T] [(v T) (n i64)])
(defn icell [] (-> (ptr P)) (primitive/alloc-static P (P :a 1 :b 2)))
(defn mcell [] (-> (ptr P)) (own-cell P))
(defn vcell [] (-> (ptr P)) (.cell (var-static P (P :a 3 :b 4))))
(defn bcell [] (-> (ptr P)) (primitive/field (let [box (primitive/alloc-static (Box P))] box) v))
(defn guard [] (-> (ptr i64)) (primitive/alloc-static i64 1111))
(def at-b (Var :cell (primitive/alloc-static (ptr i64))))
(defn point! [] (-> i64) (primitive/store! (.cell at-b) (primitive/field (icell) b)) 0)
(defn put! [(p (ptr P)) (n i64)] (-> i64) (set! (.a p) n) (set! (.b p) (+ n 1)) 0)
(defn got [(p (ptr P))] (-> i64) (+ (* 1000 (.a p)) (.b p)))
(defn fill! [] (-> i64) (put! (icell) 10) (put! (mcell) 20) (put! (vcell) 30) (put! (bcell) 40) 0)
"""
    kept = [("(got (icell))", "10011"), ("(got (mcell))", "20021"), ("(got (vcell))", "30031"), ("(got (bcell))", "40041"),
            ("(primitive/load (guard))", "1111"), ("(primitive/load (primitive/load (.cell at-b)))", "11")]
    for how, form in (("grown", P_MORE), ("with its fields changed about", P_SWAPPED)):
        run("laid out " + how, laid, [
            ("(fill!)", "0"), ("(point!)", "0"), *kept, (form, ["(changed P)", "-reset"]), *kept,
            *([("(.z (icell))", "77"), ("(.z (mcell))", "77"), ("(.z (bcell))", "77")] if form is P_MORE else []),
            # what points into it points at it as it is
            ("(do (set! (.b (icell)) 12) 0)", "0"), ("(primitive/load (primitive/load (.cell at-b)))", "12"),
            ("(do (set! (.b (icell)) 11) 0)", "0"),
            ("(defn icell [] (-> (ptr P)) 1 (primitive/alloc-static P (P :a 1 :b 2)))", ["(redefined icell)", "-reset"]), *kept,
            (P, ["(changed P)"]), *kept])
    run("laid out in the save that edits it", laid, [
        ("(fill!)", "0"),
        ("save", P, P_MORE, ["(changed P)"]), *kept[:4],
        ("save", "(primitive/alloc-static P (P :a 1 :b 2))", "(primitive/alloc-static P (P :a 5 :b 6))", ["(redefined icell)"]), *kept[:4]])

    run("what it starts with no longer its type's", laid, [
        ("(fill!)", "0"),
        ("(defstruct P [(a i64) (b f64 :default 2.5)])", ["(changed P)", "(paused icell", "(paused vcell", "-reset"]),
        ("(defn icell [] (-> (ptr P)) (primitive/alloc-static P (P :a 1 :b 2.0)))", ["(redefined icell)", "-reset"]),
        ("(.a (icell))", "10"), ("(.b (icell))", "2.5"), ("(.a (mcell))", "20")])

    # a generic's
    generic = P + """
(defstruct Box [T] [(v T) (n i64)])
(defn slot [T] [] (-> (ptr T)) (primitive/alloc-static T))
(defn boxed [T] [] (-> (ptr (Box T))) (primitive/alloc-static (Box T)))
(defn fixed [T] [(of T)] (-> (ptr P)) (primitive/alloc-static P (P :a 1 :b 2)))
(defn tally [T] [] (-> (ptr i64)) (primitive/alloc-static i64 50))
(defn got [(p (ptr P))] (-> i64) (+ (* 1000 (.a p)) (.b p)))
(defn put! [(p (ptr P)) (n i64)] (-> i64) (set! (.a p) n) (set! (.b p) (+ n 1)) 0)
(defn plain-slot [] (-> i64) (primitive/load (slot [i64])))
"""
    refused = ["needs-migration", "storage of its own"]
    run("a generic's, at the type", generic, [
        ("(put! (slot [P]) 10)", "0"), ("(add! (slot [i64]) 5)", "5"), ("(add! (tally [P]) 1)", "51"),
        (P_MORE, refused + ["`app.slot`"]), ("(got (slot [P]))", "10011"),
        (P_SWAPPED, refused), ("(got (slot [P]))", "10011"),
        (P_SWAPPED + "\n(live/unreached P)", ["(changed P)"]),
        ("(got (slot [P]))", "0"), ("(primitive/load (slot [i64]))", "5"), ("(add! (tally [P]) 1)", "52"),
        ("(put! (slot [P]) 10)", "0"),
        ("(defn slot [T] [] (-> (ptr T)) 1 (primitive/alloc-static T))", ["(redefined slot)", "-reset"]),
        ("(got (slot [P]))", "10011"), ("(plain-slot)", "5"),
        # its type parameter by another name
        ("(defn slot [U] [] (-> (ptr U)) 2 (primitive/alloc-static U))", ["-reset"]),
        ("(got (slot [P]))", "10011"), ("(primitive/load (slot [i64]))", "5")])
    run("a generic's, of an array of the type", generic, [
        ("(put! (primitive/index (slot [(array P 3)]) 2) 10)", "0"), (P_MORE, refused + ["`app.slot`"])])
    run("a generic's, of what holds the type", generic, [
        ("(put! (primitive/field (boxed [P]) v) 10)", "0"), (P_MORE, refused + ["`app.boxed`"])])
    run("a generic's, whatever its argument", generic, [
        ("(put! (fixed 1) 10)", "0"), (P_MORE, refused + ["`app.fixed`"]), ("(got (fixed 1))", "10011"),
        (P_MORE + "\n(live/unreached P)", ["(changed P)"]), ("(got (fixed 1))", "1002"), ("(.z (fixed 1))", "77"),
        ("(put! (fixed 1) 20)", "0"),
        ("(defn fixed [T] [(of T)] (-> (ptr P)) 1 (primitive/alloc-static P (P :a 1 :b 2)))", ["(redefined fixed)", "-reset"]),
        ("(got (fixed 1))", "20021")])
    run("a generic's, of another type", generic, [
        ("(add! (slot [i64]) 5)", "5"), ("(add! (tally [P]) 1)", "51"), (P_MORE, ["(changed P)"]),
        ("(primitive/load (slot [i64]))", "5"), ("(add! (tally [P]) 1)", "52")])

    # what still calls the function as it was
    run("a version's", """
(defn count [] (-> i64) (let [n (primitive/alloc-static i64 100)] (add! n 1)))
(defn* as-it-was [] (-> i64) (count))
""", [
        ("(count)", "101"), ("(as-it-was)", "102"),
        ("(defn count [(by i64)] (-> i64) (let [n (primitive/alloc-static i64 100)] (add! n by)))", ["(retyped count)"]),
        ("(as-it-was)", "103"), ("(count 10)", "113"),
        ("(defn count [] (-> i64) (let [n (primitive/alloc-static i64 100)] (add! n 2)))", ["(retyped count)"]),
        ("(count)", "115"), ("(as-it-was)", "117")])

    # an error in a function that has storage is Coil's, where it is written
    run("an error in one that has storage", "(defn f [] (-> i64) (let [c (primitive/alloc-static i64 3)] (add! c 1)))", [
        ("(f)", "4"),
        ("(defn f [] (-> i64)\n  (let [c (primitive/alloc-static i64 3)]\n    (add! c 1.5)))", ["does-not-compile", "app.f", "<jit>:3", "-live", "-static"]),
        ("(defn f [] (-> i64)\n  (let [c (primitive/alloc-static i64 nothing)]\n    (add! c 1)))", ["does-not-compile", "nothing", "<jit>:2", "-live.", "-f--static"]),
        ("(defn f [] (-> i64) (let [c (primitive/alloc-static i64 2.5)] (add! c 1)))", ["does-not-compile", "app.f"]),
        ("(f)", "5")])

    # in a function in it, and in a loop
    run("in a closure, and in a loop", """
(defn each [(f (fnptr (cc/NativeCc::C) [i64] i64)) (n i64)] (-> i64) (let [(mut t) 0] (for [i (range 0 n)] (set! t (primitive/call-ptr f i))) (load t)))
(defn looped [] (-> i64) (let [(mut t) 0] (for [i (range 0 3)] (let [c (primitive/alloc-static i64 10)] (set! t (add! c 1)))) (load t)))
(defn arm [(x bool)] (-> i64) (if x (let [c (primitive/alloc-static i64 10)] (add! c 1)) (let [c (primitive/alloc-static i64 20)] (add! c 1))))
""", [
        ("(looped)", "13"), ("(defn looped [] (-> i64) (let [(mut t) 0] (for [i (range 0 2)] (let [c (primitive/alloc-static i64 10)] (set! t (add! c 1)))) (load t)))", ["-reset"]),
        ("(looped)", "15"), ("(arm true)", "11"), ("(arm false)", "21"),
        ("(defn arm [(x bool)] (-> i64) (if x (let [c (primitive/alloc-static i64 10)] (add! c 2)) (let [c (primitive/alloc-static i64 20)] (add! c 2))))", ["-reset"]),
        ("(arm true)", "13"), ("(arm false)", "23")])

    # many edits leave one global for each name storage has been bound to
    run("storage of a name that comes and goes", "(defn f [] (-> i64) (let [c (primitive/alloc-static i64)] (add! c 1)))", [
        ("(f)", "1"),
        *[s for k in range(6) for s in (
            ("(defn f [] (-> i64) (let [d (primitive/alloc-static i64) c (primitive/alloc-static i64)] (add! d 1) (add! c 1)))", ["(redefined f)", "-reset"]),
            ("(f)", str(2 * k + 2)),
            ("(defn f [] (-> i64) (let [c (primitive/alloc-static i64)] (add! c 1)))", ["(redefined f)", "-reset"]),
            ("(f)", str(2 * k + 3)))]])

    print(f"storage: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
