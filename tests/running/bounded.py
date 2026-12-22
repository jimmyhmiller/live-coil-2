#!/usr/bin/env python3
"""A trait is edited in a program with generics bounded by it (research round 66,
live-coil-2-bugs c7rw0vwjzrn): it gains a method, or its methods change places, and the
generics, unedited, go on; so they do as they, and the types they take, are edited
later, with each instance's own storage as it was, and for types that are new. And a
struct is edited with an impl, the trait's or its own, of another that holds it
(c7s3y9ufs8t).

    tests/running/bounded.py [NAME…]         (compiler from $COIL, else `coil`)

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
(import "coil.cc" :as cc)
(import "coil.var" :use [Var var-static])

(defstruct P [(a i64) (b i64)])
(deftrait Speak [Self] (speak [(self (ptr Self)) (n i64)] (-> i64)))
(defstruct Dog [(age i64)])
(impl Speak Dog (speak [(self (ptr Dog)) (n i64)] (-> i64) (+ n (.age self))))
(defstruct Box [T] [(v T)])
; holds a P, and what holds it
(defstruct Cow [(w i64) (p P)])
(defstruct Herd [(n i64) (cows (array Cow 2))])
(deftrait Weigh [Self] (weigh [(self (ptr Self)) (n i64)] (-> i64)))
(impl Weigh Cow (weigh [(self (ptr Cow)) (n i64)] (-> i64) (+ n (+ (.w self) (.b (.p self))))))
(impl Weigh Herd (weigh [(self (ptr Herd)) (n i64)] (-> i64) (+ n (.n self))))
(impl Herd (count [(self (ptr Herd))] (-> i64) (.n self)))
(def herd (var-static Herd (Herd :n 4 :cows (zeroed (array Cow 2)))))
(def cow (var-static Cow (Cow :w 1 :p (P :a 2 :b 3))))
(defn talk [(T Speak)] [(x (ptr T)) (n i64)] (-> i64) (speak x n))
(defn through [(T Speak)] [(x (ptr T))] (-> i64) (talk x 1))
(defn point [(T Speak)] [(x (ptr T))] (-> P) (P :a (speak x 0) :b 7))
(defn tally [(T Speak)] [(x (ptr T))] (-> i64)
  (let [c (primitive/alloc-static i64 10) d (primitive/alloc-static T)]
    (primitive/store! c (+ (primitive/load c) (speak x 0)))
    (primitive/load c)))
(impl [(T Speak)] (Box T) (say [(self (ptr (Box T))) (n i64)] (-> i64) (speak (primitive/field self v) n)))
(def dog (var-static Dog (Dog :age 3)))
(def box (var-static (Box Dog) (Box :v (Dog :age 4))))
(defn none [(x (ptr Dog)) (n i64)] (-> i64) -1)
(def held (var-static (fnptr (cc/NativeCc::C) [(ptr Dog) i64] i64) (primitive/fnptr-of none)))
(defn hold! [] (-> i64) (primitive/store! (.cell held) (primitive/fnptr-of talk [Dog])) 0)
(defn call-held [] (-> i64) (primitive/call-ptr (get held) (.cell dog) 2))

(defn ask [] (-> i64) (talk (.cell dog) 2))
(defn ask-through [] (-> i64) (through (.cell dog)))
(defn ask-point [] (-> i64) (let [p (point (.cell dog))] (+ (* 100 (.a p)) (.b p))))
(defn ask-tally [] (-> i64) (tally (.cell dog)))
(defn ask-cow [] (-> i64) (weigh (.cell cow) 5))
(defn ask-herd [] (-> i64) (+ (* 100 (weigh (.cell herd) 5)) (count (.cell herd))))
(defn ask-say [] (-> i64) (say (.cell box) 2))

(defn* main [] (-> i64)
  (hold!)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

SPEAK, LOUD, LOW = "(speak [(self (ptr {})) (n i64)] (-> i64){})", "(loud [(self (ptr {}))] (-> i64){})", "(low [(self (ptr {}))] (-> i64){})"


def trait(*methods: str) -> str:
    return "(deftrait Speak [Self] " + " ".join(m.format("Self", "") for m in methods) + ")"


def impl(of: str, *methods: str) -> str:
    bodies = {SPEAK: " (+ n (.age self))", LOUD: " (* 2 (.age self))", LOW: " (- 0 (.age self))"}
    return f"(impl Speak {of} " + " ".join(m.format(of, bodies[m]) for m in methods) + ")"


MORE = trait(SPEAK, LOUD) + "\n" + impl("Dog", SPEAK, LOUD)
TURNED = trait(LOUD, SPEAK) + "\n" + impl("Dog", LOUD, SPEAK)
STILL = trait(SPEAK, LOUD, LOW) + "\n" + impl("Dog", SPEAK, LOUD, LOW)
P_MORE = "(defstruct P [(z i64 :default 5) (a i64) (b i64)])"
DOG_MORE = "(defstruct Dog [(tag i64 :default 9) (age i64)])"


def main() -> int:
    failures = []
    chosen = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP)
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
                        wrong.append((code, wanted, said[:600]))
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

        asks = [("(ask)", "5"), ("(ask-through)", "4"), ("(ask-point)", "307"), ("(ask-say)", "6"), ("(call-held)", "5")]
        tallied = [10]

        def tally(n: int = 3):
            tallied[0] += n
            return ("(ask-tally)", str(tallied[0]))
        for what, form in (("gains a method", MORE), ("has its methods in another order", TURNED)):
            tallied[0] = 10
            run(f"a trait {what}", [tally(), (form, ["(changed Speak)"]), *asks, tally(), ("(loud (.cell dog))", "6")])
        tallied[0] = 10
        run("a trait gains one, and then another", [
            (MORE, ["(changed Speak)"]), tally(), (STILL, ["(changed Speak)"]), *asks, tally(), ("(low (.cell dog))", "-3")])
        tallied[0] = 10
        run("a trait gains a method, and its generics are edited after", [
            tally(), (MORE, ["(changed Speak)"]), tally(),
            ("(defn talk [(T Speak)] [(x (ptr T)) (n i64)] (-> i64) (+ (speak x n) (loud x)))", ["(redefined talk)"]),
            ("(ask)", "11"), ("(ask-through)", "10"), ("(call-held)", "11"),
            ("(defn tally [(T Speak)] [(x (ptr T))] (-> i64) (let [c (primitive/alloc-static i64 10)] (primitive/store! c (+ (primitive/load c) (loud x))) (primitive/load c)))",
             ["(redefined tally)"]), tally(6), tally(6),
            ("(impl [(T Speak)] (Box T) (say [(self (ptr (Box T))) (n i64)] (-> i64) (loud (primitive/field self v))))", ["(redefined say)"]), ("(ask-say)", "8")])
        run("a trait gains a method, and a type its generics answer is laid out anew after", [
            (MORE, ["(changed Speak)"]), (P_MORE, ["(changed P)"]), *asks])
        run("a trait gains a method as such a type is laid out anew", [(MORE + "\n" + P_MORE, ["(changed P)", "(changed Speak)"]), *asks])
        # what `tally` keeps of a Dog for its instance is laid out anew with it
        run("a trait gains a method, and the type that has it is laid out anew after", [
            (MORE, ["(changed Speak)"]), (DOG_MORE, ["needs-migration", "app.tally"]), *asks,
            (DOG_MORE + "\n(live/unreached Dog)", ["(changed Dog)"]), *asks])
        run("a trait gains a method, and another type has it", [
            (MORE, ["(changed Speak)"]), ("(defstruct Cat [(age i64)])\n" + impl("Cat", SPEAK, LOUD), ["(defined speak)"]),
            ("(def cat (var-static Cat (Cat :age 8)))", "()"), ("(defn ask-cat [] (-> i64) (talk (.cell cat) 2))", ["(defined ask-cat)"]), ("(ask-cat)", "10"),
            ("(talk (.cell cat) 1)", "9"), ("(tally (.cell cat))", "18"), *asks])

        # an impl of a type that only holds the one the edit changes
        cow = "(impl Weigh Cow (weigh [(self (ptr Cow)) (n i64)] (-> i64) (+ n (+ (.w self) (* 10 (.b (.p self)))))))"
        herd = "(impl Weigh Herd (weigh [(self (ptr Herd)) (n i64)] (-> i64) (+ n (+ 1 (.n self)))))\n(impl Herd (count [(self (ptr Herd))] (-> i64) (+ 2 (.n self))))"
        for order in ("first", "last"):
            both = [P_MORE, cow, herd][::1 if order == "first" else -1]
            run(f"a struct, {order}, with impls of what holds it", [
                ("(ask-cow)", "9"), ("(ask-herd)", "904"), ("\n".join(both), ["(changed P)"]), ("(ask-cow)", "36"), ("(ask-herd)", "1006"), *asks,
                ("(.w (.cell cow))", "1"), ("(.z (.p (.cell cow)))", "5")])

    print(f"bounded: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
