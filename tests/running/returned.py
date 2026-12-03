#!/usr/bin/env python3
"""An edit that lays a type out anew and defines again what returns it, in one
request, gives what calls it the value as it is laid out now (research round 64,
live-coil-2-bugs c7mhu8fxup6): the stub a call goes through is of the type as it was
otherwise, and answers garbage or crashes, as a value to 16 bytes comes back in
registers and a larger one where its caller says.

For a function, a generic one, one of another module, a method of another type and of
the type that holds it; that returns the type, or what holds it; the edit written with
the type first, last, and alone. (An edit to a type that a trait's method returns, or
that a `defn*` uses, is refused.)

    tests/running/returned.py [NAME…]         (compiler from $COIL, else `coil`)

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

KINDS = """(module kinds)
(import "coil.primitive" :as primitive)
(defstruct P [(a i64) (b i64)])
(defn far [(k i64)] (-> P) (P :a k :b (+ k 1)))
"""

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "kinds" :as kinds)
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.var" :use [Var var-static])

(defstruct P [(a i64) (b i64)])
(defstruct Q [(q i64)])
(defstruct Holder [(p P) (n i64)])
(def holder (var-static Holder (Holder :p (P :a 1 :b 2) :n 9)))

(defn f [(k i64)] (-> P) (P :a k :b (+ k 1)))
(defn f-some [(k i64)] (-> (Option P)) (Some (P :a k :b (+ k 1))))
(defn f-holder [(k i64)] (-> Holder) (Holder :p (P :a k :b (+ k 1)) :n 5))
(defn f-of [T] [(x T) (k i64)] (-> P) (P :a k :b (+ k 1)))
(defn takes [(p P) (k i64)] (-> i64) (+ (+ (* 100 (.a p)) (.b p)) k))
(impl Q
  (make [(self (ptr Q)) (k i64)] (-> P) (P :a k :b (+ k 1))))
(impl Holder
  (first [(self (ptr Holder)) (k i64)] (-> P) (P :a k :b (+ k 1))))
(const K 7)
(defn step [(k i64)] (-> i64) (+ k 1))
(defstruct R [(r i64)])
(impl R
  (one [(self (ptr R))] (-> i64) 1)
  (of-p [(self (ptr R))] (-> i64) (let [p (f 10)] (+ (* 100 (.a p)) (.b p))))
  (of-k [(self (ptr R))] (-> i64) K)
  (of-step [(self (ptr R))] (-> i64) (step 1)))
(def r-of (var-static R (R :r 1)))
(def q (var-static Q (Q :q 1)))

(defn both [(p P)] (-> i64) (+ (* 100 (.a p)) (.b p)))
(defn ask-f [] (-> i64) (let [p (f 10)] (+ (* 100 (.a p)) (.b p))))
(defn ask-some [] (-> i64) (match (f-some 10) (Some [p] (+ (* 100 (.a p)) (.b p))) (None [] -1)))
(defn ask-holder [] (-> i64) (let [h (f-holder 10)] (+ (* 100 (.a (.p h))) (.b (.p h)))))
(defn ask-of [] (-> i64) (let [p (f-of 1.5 10)] (+ (* 100 (.a p)) (.b p))))
(defn ask-takes [] (-> i64) (takes (f 10) 0))
(defn ask-make [] (-> i64) (let [p (make (.cell q) 10)] (+ (* 100 (.a p)) (.b p))))
(defn pass-make [] (-> i64) (takes (make (.cell q) 10) 0))
(defn ask-first [] (-> i64) (let [p (first (.cell holder) 10)] (+ (* 100 (.a p)) (.b p))))
(defn ask-far [] (-> i64) (let [p (kinds/far 10)] (+ (* 100 (.a p)) (.b p))))
(defn held [] (-> i64) (+ (* 100 (.a (.p (load (.cell holder))))) (.n (load (.cell holder)))))

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

GREW = "(defstruct P [(a i64) (b i64) (c i64 :default 5)])"
FIRST = "(defstruct P [(c i64 :default 5) (a i64) (b i64)])"
SWAPPED = "(defstruct P [(b i64) (a i64)])"
LARGE = "(defstruct P [(a i64) (b i64) (d (array i64 9) :default (zeroed (array i64 9)))])"

# what is sent with the type, and which of what is asked goes by it
SENT = {
    "function": ("(defn f [(k i64)] (-> P) (P :a (+ k 10) :b (+ k 11)))", ["(ask-f)", "(ask-takes)"]),
    "option": ("(defn f-some [(k i64)] (-> (Option P)) (Some (P :a (+ k 10) :b (+ k 11))))", ["(ask-some)"]),
    "holds it": ("(defn f-holder [(k i64)] (-> Holder) (Holder :p (P :a (+ k 10) :b (+ k 11)) :n 5))", ["(ask-holder)"]),
    "generic": ("(defn f-of [T] [(x T) (k i64)] (-> P) (P :a (+ k 10) :b (+ k 11)))", ["(ask-of)"]),
    "method": ("(impl Q (make [(self (ptr Q)) (k i64)] (-> P) (P :a (+ k 10) :b (+ k 11))))", ["(ask-make)", "(pass-make)"]),
    "method of what holds it": ("(impl Holder (first [(self (ptr Holder)) (k i64)] (-> P) (P :a (+ k 10) :b (+ k 11))))", ["(ask-first)"]),
}
EVERY = [a for _, asked in SENT.values() for a in asked]


def main() -> int:
    failures = []
    chosen = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work / "app.coil").write_text(APP)
        (work / "kinds.coil").write_text(KINDS)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1

        def run(what: str, steps) -> None:
            """STEPS on a program of its own: `(CODE, WANTED, NS)`, WANTED the answer,
            or, a list, what is in it."""
            if chosen and not any(c in what for c in chosen):
                return
            (work / ".nrepl-port").unlink(missing_ok=True)
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            wrong = []
            at = ""
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=120)
                for code, wanted, *ns in steps:
                    at = code
                    r = client.eval(code, ns=ns[0] if ns else "app")
                    said = r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))
                    if not (said == wanted if isinstance(wanted, str) else all(w in said for w in wanted)):
                        wrong.append((code, wanted, said[:500]))
                client.close()
            except (OSError, EOFError) as error:
                wrong.append((repr(error), program.poll(), at))
            finally:
                program.kill()
                program.wait()
            print(("FAIL " if wrong else "ok   ") + what, flush=True)
            if wrong:
                for w in wrong[:4]:
                    print(f"     {w}")
                failures.append(what)

        def asked(now) -> list:
            return [(a, "2021" if a in now else "1011") for a in EVERY]

        shapes = {"grown": GREW, "with a field in front": FIRST, "with its fields changed about": SWAPPED, "grown large": LARGE}
        for shape, form in shapes.items():
            run(f"P {shape}, alone", [(form, ["(changed P)"]), *asked([]), ("(held)", "109")])
            for what, (sent, by) in SENT.items():
                for order in ("first", "last"):
                    both = form + "\n" + sent if order == "first" else sent + "\n" + form
                    run(f"P {shape}, {order}, with what returns it, a {what}", [(both, ["(changed P)"]), *asked(by), ("(held)", "109")])
        BACK = "(defstruct P [(a i64) (b i64)])"
        every = "\n".join(sent for sent, _ in SENT.values())
        run("P grown, with all of them, and put back with all of them", [
            (GREW + "\n" + every, ["(changed P)"]), *asked(EVERY), ("(held)", "109"),
            (BACK + "\n" + every, ["(changed P)"]), *asked(EVERY), ("(held)", "109"),
            (SENT["function"][0].replace("(+ k 10)", "k").replace("(+ k 11)", "(+ k 1)"), ["(redefined f)"]),
            *asked([a for a in EVERY if a not in SENT["function"][1]])])
        for what, (sent, by) in SENT.items():
            run(f"P grown and put back, each time with what returns it, a {what}", [
                (GREW + "\n" + sent, ["(changed P)"]), *asked(by), (BACK + "\n" + sent, ["(changed P)"]), *asked(by), ("(held)", "109")])
        run("P grown and put back, alone", [(GREW, ["(changed P)"]), *asked([]), (BACK, ["(changed P)"]), *asked([]),
                                            (GREW, ["(changed P)"]), *asked([]), ("(held)", "109")])
        # an impl is sent whole, though one of its methods changed: the others are
        # compiled again by what the edit does besides
        impl = ("(impl R (one [(self (ptr R))] (-> i64) 2)"
                " (of-p [(self (ptr R))] (-> i64) (let [p (f 10)] (+ (* 100 (.a p)) (.b p))))"
                " (of-k [(self (ptr R))] (-> i64) K)"
                " (of-step [(self (ptr R))] (-> i64) (step 1)))")
        for order in (0, 1):
            def sent_with(other: str) -> str:
                return "\n".join([other, impl][::-1 if order else 1])
            said = ["first", "last"][order]
            run(f"P with a field in front, {said}, with an impl one method of which changed", [
                (sent_with(FIRST), ["(changed P)", "(redefined one)"]), ("(one (.cell r-of))", "2"), ("(of-p (.cell r-of))", "1011"), *asked([])])
            run(f"a constant, {said}, with an impl one method of which changed", [
                (sent_with("(const K 8)"), ["(redefined K)", "(redefined one)"]), ("(one (.cell r-of))", "2"), ("(of-k (.cell r-of))", "8")])
            run(f"a function given other types, {said}, with an impl one method of which changed", [
                (sent_with("(defn step [(k i64) (by i64)] (-> i64) (+ k by))"), ["(retyped step)", "(redefined one)", "(paused of-step"]),
                ("(one (.cell r-of))", "2"), ("(of-p (.cell r-of))", "1011")])
        run("what takes it, with it", [
            (GREW + "\n(defn takes [(p P) (k i64)] (-> i64) (+ (+ (* 100 (.a p)) (.b p)) (+ k (.c p))))", ["(changed P)"]),
            ("(ask-takes)", "1016"), ("(ask-f)", "1011")])
        run("its parameter by another name, with it", [
            (GREW + "\n(defn f [(n i64)] (-> P) (P :a (+ n 10) :b (+ n 11)))", ["(changed P)"]), *asked(SENT["function"][1])])
        run("another module's, with it", [
            (GREW + "\n(defn far [(k i64)] (-> P) (P :a (+ k 10) :b (+ k 11)))", ["(changed P)"], "kinds"),
            ("(ask-far)", "2021"), *asked([])])

    print(f"returned: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
