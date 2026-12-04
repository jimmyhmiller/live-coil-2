#!/usr/bin/env python3
"""What an eval's code may be (SPEC.md A3): definitions, or one expression. Only
comments is no code, answered `()`. An expression with anything after it is
refused by live, and one after definitions by Coil, whose diagnostic stays as it
is, with a note of live's before it. Nothing of either is run or defined
(research round 70, c8ayor8te5f).

    tests/running/eval_forms.py         (compiler from $COIL, else `coil`)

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
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "coil.var" :use *)
(import "coil.primitive" :as primitive)

(import "app.macros" :use *)

(defn f [] (-> i64) 1)
(def count (var-static i64 0))
(defn bump! [] (-> i64) (do (set count (+ (get count) 1)) (get count)))

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

MACROS = """(module app.macros)
(export defines)
(defn defines [(name Code) (value Code)] (-> Code)
  `(defn ~name [] (-> i64) ~value))
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen: str) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     {seen[-1500:]}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(APP)
        (work / "app").mkdir()
        (work / "app" / "macros.coil").write_text(MACROS)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        built = subprocess.run([COIL, "build", "app.coil", "-o", "program", "--emit-state", "program.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        said = built.stdout + built.stderr
        if built.returncode != 0:
            print(f"FAIL the program builds\n{said}")
            return 1
        program = subprocess.Popen([str(work / "program")], cwd=work, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                port = work / ".nrepl-port"
                if port.exists() and port.read_text().strip():
                    break
                time.sleep(0.05)
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()), timeout=60)

            def value(code: str) -> str:
                r = client.eval(code, ns="app")
                return r.get("value", "") or ("ERR " + r.get("err", ""))

            for code in ("", "; only a comment", ";;; a doc comment\n", "\n; a\n\n; (b\n", "(module app) ; a"):
                check(f"{code!r} is no code: ()", value(code) == "()", value(code))
            for code, want in (("(+ 1 2) ; note", "3"), ("; before\n(+ 1 2)\n; after", "3"), ("(+ 1 ; in\n 2)", "3"),
                               ("(f)", "1")):
                check(f"{code!r} runs", value(code) == want, value(code))

            # an expression, and more
            for code, first, count in (("(bump!) (bump!)", "(bump!)", 2), ("(bump!)\n(defn x1 [] (-> i64) 3)", "(bump!)", 2),
                                       ("7 8 9", "7", 3), ("(do\n (bump!))\n(bump!)", "(do …", 2)):
                r = client.eval(code, ns="app")
                err = r.get("err", "")
                check(f"{code!r} is refused by live", r.get("ex") == "not-implemented" and f"`{first}" in err
                      and f"This one is {count} forms" in err and "live." not in err, repr(r))
            check("nothing of them ran", value("(get count)") == "0", value("(get count)"))
            check("nor was defined", "undefined function 'x1'" in value("(x1)"), value("(x1)"))

            # definitions, and then an expression
            for code, last in (("(defn x2 [] (-> i64) 4)\n(x2)", "`(x2)`"), ("(defn x2 [] (-> i64) 4)\n7", "`7`"),
                               ("(defn x2 [] (-> i64) 4)\n(bump!) ; now", "`(bump!)`"),
                               ("(defn x2 [] (-> i64) 4)\n(+ 1 2)\n(defn x3 [] (-> i64) 4)", "`(+ 1 2)`")):
                r = client.eval(code, ns="app")
                check(f"{code!r} is refused, with a note that names the expression",
                      r.get("ex") == "does-not-compile" and "live: " + last in r["notes"] and "send it by itself" in r["notes"]
                      and r.get("err", "").startswith("error: ") and "send it by itself" not in r["err"], repr(r))
            check("nothing of them was defined", "undefined function 'x2'" in value("(x2)"), value("(x2)"))
            check("nor ran", value("(get count)") == "0", value("(get count)"))

            # code that does not read is Coil's to refuse, where it was written, and
            # not within what live writes around an expression
            for code, why, line in (("(+ 1 2", "unclosed '('", "(+ 1 2"), ("(+ 1 2))", "unexpected ')'", "(+ 1 2))"),
                                    (")", "unexpected ')'", ")"), ("(bump!)) (bump!", "unexpected ')'", "(bump!)) (bump!"),
                                    ("(defn x8 [] (-> i64) 1", "unclosed '('", "(defn x8 [] (-> i64) 1")):
                r = client.eval(code, ns="app", file="typed.coil", line=40)
                err = r.get("err", "")
                check(f"{code!r} does not read", r.get("ex") == "does-not-compile" and why in err and "typed.coil:40:" in err
                      and f"| {line}\n" in err and "live" not in err and r["notes"] == "", repr(r))
            check("and none of it ran", value("(get count)") == "0", value("(get count)"))

            # what uses Code exists only while compiling: refused with Coil's reason, and
            # the program goes on (c8bimg8nrhc)
            only = "so it exists only while compiling and cannot run"
            for code in ("'(1 2)", "'a", "'7", "`(a b)", "(quote (1 2))", "(do '(1 2) 3)", "(let [c '(1 2)] c)",
                         "(primitive/code-count '(1 2))"):
                r = client.eval(code, ns="app")
                err = r.get("err", "")
                check(f"{code!r} cannot run", r.get("ex") == "does-not-compile" and only in err
                      and "the expression uses Code" in err and "live" not in err, repr(r))
            said = value("(defn counts [] (-> i64) (primitive/code-count '(1 2 3)))")
            check("a function that uses Code inside is defined", "(defined counts)" in said, said)
            for code in ("(counts)", "(+ 1 (counts))", "(do (bump!) (counts))"):
                r = client.eval(code, ns="app")
                err = r.get("err", "")
                check(f"{code!r} cannot run, and the function is named", r.get("ex") == "does-not-compile" and only in err
                      and "the expression reaches 'app.counts'" in err and "live" not in err, repr(r))
            check("but is computed at compile time", value("(comptime (counts))") == "3", value("(comptime (counts))"))
            said = value("(defn through [] (-> i64) (+ 1 (counts)))")
            r = client.eval("(through)", ns="app")
            check("nor does what calls it through another", "ERR" in said or only in r.get("err", ""), said + repr(r))
            check("none of it ran, and the program goes on", value("(get count)") == "0" and program.poll() is None, value("(get count)"))

            # such a function is not given again while the program runs, and the client is
            # told which one it is (c8bimhjx9rx)
            for code, name in (("(defn counts [] (-> i64) 9)", "counts"), ("(defn through [] (-> i64) 5)", "through")):
                r = client.eval(code, ns="app")
                check(f"{code!r} is refused, with a note that says why", r.get("ex") == "does-not-compile"
                      and f"live: the program has `{name}`, which this edit defines again, only while compiling" in r["notes"] and only in r.get("err", ""), repr(r))
            r = client.eval("(defn f [] (-> i64) (primitive/code-count '(1 2)))", ns="app")
            check("a function that runs is not made one, and that is its own mistake", only in r.get("err", "")
                  and r["notes"] == "" and value("(f)") == "1", repr(r))
            said = value("(defn counted [] (-> i64) 9)")
            check("another name is defined", "(defined counted)" in said and value("(counted)") == "9", said)

            # what an edit computes runs the functions the program has: one it mends is named,
            # as it may be what did not end (c8byihx9zup)
            broken = {"panics": "(defn mend [(k i64)] (-> i64) (if (> k 0) (panic \"as it was\") 0))",
                      "recurses": "(defn mend [(k i64)] (-> i64) (+ 1 (mend (+ k 1))))",
                      "loops": "(defn mend [(k i64)] (-> i64) (let [(mut t) k] (loop (if (< (load t) 0) (break) (set! t (+ 1 (% (load t) 7))))) (load t)))"}
            value("(defn via [(k i64)] (-> i64) k)")
            for what, g in broken.items():
                value(g)
                value("(defn via [(k i64)] (-> i64) (mend k))")
                mended, constant = "(defn mend [(k i64)] (-> i64) (* k 10))", f"(const N{what} (comptime (via 4)))"
                sent = client.send(op="eval", code=mended + "\n" + constant, ns="app")
                if what == "loops":
                    time.sleep(3)
                    client.send(op="interrupt", **{"interrupt-id": sent})
                notes, r = "", {}
                while "status" not in r:
                    m = client.receive()
                    if m.get("id") == sent:
                        r = m
                        notes += "" if "status" in m else m.get("err", "")
                check(f"an edit that mends what {what}, with a constant it computes, says what to do",
                      "err" in r and "This one defines `mend` again" in notes and "Send it by itself first" in notes, (notes, r))
                said = value(mended) + value(constant)
                check("and so it lands", "(redefined mend)" in said and value(f"N{what}") == "40", said)
            r = client.eval("(defn fresh [(k i64)] (-> i64) (panic \"new\"))\n(const NF (comptime (if (> (via 1) 0) (panic \"own\") 1)))", ns="app")
            check("one that defines nothing again has no such note", "compile time" in r.get("err", "") and r["notes"] == "", repr(r))

            # Coil's reason why a value has no type is all that is said
            for code, why in (("()", "`()` is not an expression"), ("(())", "expected a symbol head"),
                              ("((fnptr-of f) 1)", "expected a symbol head")):
                r = client.eval(code, ns="app")
                err = r.get("err", "")
                check(f"{code!r} is refused by Coil alone", r.get("ex") == "does-not-compile" and err.startswith("error: ")
                      and why in err and "live" not in err, repr(r))

            # what is wrong in a definition is the definition's alone
            r = client.eval("(defn x4 [] (-> i64) (nope))\n(defn x5 [] (-> i64) 1)", ns="app")
            check("a definition that does not compile has no note", r.get("ex") == "does-not-compile" and r["notes"] == "", repr(r))

            # a macro's call that defines something is a definition among others
            said = value("(defn x6 [] (-> i64) 6)\n(defines x7 7)")
            check("a macro's call lands with definitions", "(defined x6)" in said and "(defined x7)" in said, said)
            check("and both run", value("(+ (x6) (x7))") == "13", value("(+ (x6) (x7))"))
            check("an import, and then an expression", value('(import "coil.math" :as m)\n(+ 1 (f))') == "2", value("(f)"))
            client.close()
        finally:
            program.kill()
            program.wait()
    print(f"eval forms: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
