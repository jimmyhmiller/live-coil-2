#!/usr/bin/env python3
"""An expression's value prints whether or not its type has `Display`.

    tests/running/printing.py              (compiler from $COIL, else `coil`)

A live program holds a list of structs with sums in them, behind a pointer. An
expression sent over nREPL answers its value:

- one whose type has `Display` as `{}` prints it, as always;
- a struct with no `Display` as its fields, text quoted;
- a sum of a module the expression's module does not import as its variant;
- a pointer to a struct as what it points at, and a list as its elements;
- an expression that does not compile with Coil's diagnostic, as always,
  though Coil finds the mistake only after checking it;
- a pointer inside the value as where it points, not followed: it may point
  at nothing the program has;
- and the expression runs once: its type is learned by checking it, not by
  running it;
- a list prints at most 100 of its elements and says how many more there are;
  an eval's `print-length` says how many (-1 all), as `live eval
  --print-length N` does, and `LIVE_PRINT_LENGTH` where the program runs
  says how many by default. A `LIVE_PRINT_LENGTH` that is not a number, 0 or
  more, or -1 stops the program, saying so.

Exit 0 when every check holds.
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
(import "live")

(defstruct Label [(text (slice u8)) (size i64)])

(defsum Shape (Dot) (Box [(w i64) (h i64)]) (Tagged [(l Label) (inner (Option i64))]))
"""

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.io" :use *)
(import "coil.time" :as time)
(import "coil.arraylist" :use *)
(import "coil.alloc" :use [malloc-allocator])
(import "coil.primitive" :as primitive)
(import "shapes" :as sh)

(defstruct Todo [(title (slice u8)) (done bool) (shape sh/Shape)])

(defstruct World [(todos (ArrayList Todo)) (looks i64)])

(defn the-world [] (-> (ptr World)) (primitive/alloc-static World))

(defn setup! [] (-> i64)
  (let [w (the-world)]
    (set! (.todos w) (ArrayList::new [Todo] (malloc-allocator)))
    (push! (mut (.todos w)) (Todo :title "buy milk" :done false :shape (sh/Shape::Box 2 3)))
    (push! (mut (.todos w))
           (Todo :title "call" :done true :shape (sh/Shape::Tagged (sh/Label :text "hi" :size 4) (Some 9))))
    0))

(defn look! [] (-> Todo)
  (set! (.looks (the-world)) (+ (.looks (the-world)) 1))
  (get (.todos (the-world)) 0))

(defn many [] (-> (ArrayList i64))
  (let [(mut l) (ArrayList::new [i64] (malloc-allocator))]
    (for [i (range 0 250)] (push! (mut l) i))
    (load l)))

(defn nested [] (-> (ArrayList (ArrayList i64)))
  (let [(mut l) (ArrayList::new [(ArrayList i64)] (malloc-allocator))]
    (for [i (range 0 3)]
      (let [(mut m) (ArrayList::new [i64] (malloc-allocator))]
        (push! (mut m) i)
        (push! (mut m) (* i 10))
        (push! (mut l) (load m))))
    (load l)))

(defstruct Holder [(cursor (ptr Todo)) (n i64)])

;;; A pointer inside a value that points at nothing the program has.
(defn holder [] (-> Holder) (Holder :cursor (primitive/cast (ptr Todo) 24) :n 1))

(defn* main [] (-> i64)
  (setup!)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {seen!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "app.coil").write_text(APP)
        (work / "shapes.coil").write_text(SHAPES)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1
        live = work / "live-bin"
        tool = subprocess.run([COIL, "build", "-o", str(live)], cwd=ROOT / "tools" / "live",
                              capture_output=True, text=True)
        if tool.returncode != 0:
            print(f"FAIL live builds\n{tool.stdout}{tool.stderr}")
            return 1

        def start(**more):
            port_file = work / ".nrepl-port"
            if port_file.exists():
                port_file.unlink()
            program = subprocess.Popen([str(work / "app")], cwd=work, env=dict(os.environ, **more),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            for _ in range(200):
                if port_file.exists() and port_file.read_text().strip():
                    break
                if program.poll() is not None:
                    break
                time.sleep(0.05)
            return program

        program = start()
        try:
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()))

            def value(expr: str) -> str:
                reply = client.eval(expr, ns="app")
                return reply.get("value", reply.get("err", repr(reply)))

            check("a value whose type has Display prints as {} prints it",
                  value("(.title (get (.todos (the-world)) 0))") == "buy milk",
                  value("(.title (get (.todos (the-world)) 0))"))
            got = value("(get (.todos (the-world)) 0)")
            check("a struct with no Display prints as its fields, text quoted",
                  got == '(Todo :title "buy milk" :done false :shape (Box 2 3))', got)
            got = value("(.shape (get (.todos (the-world)) 1))")
            check("a sum of a module the expression's does not import prints as its variant",
                  got == '(Tagged (Label :text "hi" :size 4) (Some 9))', got)
            got = value("(the-world)")
            check("a pointer to a struct prints as what it points at, and a list as its elements",
                  got.startswith('&(World :todos [(Todo :title "buy milk"') and got.endswith(":looks 0)")
                  and '(Todo :title "call" :done true' in got, got)
            reply = client.eval("(+ 1 true)", ns="app")
            check("an expression that does not compile answers Coil's diagnostic",
                  "eval-error" in reply.get("status", []) and "has type bool but expected i64" in reply.get("err", ""),
                  reply)
            reply = client.eval("(+ 1 (primitive/fnptr-of nope))", ns="app")
            check("a mistake Coil finds after the check answers Coil's diagnostic, not live's",
                  "eval-error" in reply.get("status", []) and "nope" in reply.get("err", "")
                  and "live's mistake" not in reply.get("err", "") and reply.get("ex") == "does-not-compile",
                  reply)
            got = value("(holder)")
            check("a pointer inside the value prints as where it points, and is not followed",
                  got == "(Holder :cursor #<(ptr app.Todo) 0x18> :n 1)" and program.poll() is None,
                  (got, program.poll()))
            got = value("(look!)")
            check("an expression with no Display prints", got.startswith('(Todo :title "buy milk"'), got)
            check("and runs once", value("(.looks (the-world))") == "1", value("(.looks (the-world))"))

            def limited(expr: str, n: int) -> str:
                reply = client.eval(expr, ns="app", **{"print-length": n})
                return reply.get("value", reply.get("err", repr(reply)))

            got = value("(many)")
            check("a list prints 100 of its elements and how many more there are",
                  got.startswith("[0 1 2 ") and got.endswith(" 98 99 … 150 more]"), got)
            got = limited("(many)", 3)
            check("an eval's print-length says how many", got == "[0 1 2 … 247 more]", got)
            got = limited("(many)", 0)
            check("none of them, when it says 0", got == "[… 250 more]", got)
            got = limited("(many)", -1)
            check("all of them, when it says -1",
                  got.startswith("[0 1 ") and got.endswith(" 248 249]") and "more" not in got, got[-40:])
            got = limited("(slice (many))", 4)
            check("a slice prints as a list does", got == "[0 1 2 3 … 246 more]", got)
            got = value("[1 2 3]")
            check("and an array", got == "[1 2 3]", got)
            got = limited("(nested)", 2)
            check("a list of lists prints each, as many of each",
                  got == "[[0 0] [1 10] … 1 more]", got)
            got = value("(.title (get (.todos (the-world)) 1))")
            check("text is still text, not a list of bytes", got == "call", got)
            got = limited("(the-world)", 1)
            check("a list inside the value prints as many",
                  got.startswith('&(World :todos [(Todo :title "buy milk"') and '… 1 more] :looks 1)' in got, got)
            cli = subprocess.run([str(live), "eval", "--print-length", "2", "(many)", "app"], cwd=work,
                                 capture_output=True, text=True)
            check("live eval --print-length says how many",
                  cli.returncode == 0 and cli.stdout.strip() == "[0 1 … 248 more]", (cli.returncode, cli.stdout, cli.stderr))
            cli = subprocess.run([str(live), "eval", "--print-length", "lots", "(many)", "app"], cwd=work,
                                 capture_output=True, text=True)
            check("live eval --print-length takes only a number, 0 or more, or -1",
                  cli.returncode == 2 and "--print-length N" in cli.stderr, (cli.returncode, cli.stderr))
            client.close()
        finally:
            program.kill()
            program.wait()

        program = start(LIVE_PRINT_LENGTH="5")
        try:
            client = nrepl.Client(int((work / ".nrepl-port").read_text().strip()))
            got = client.eval("(many)", ns="app").get("value", "")
            check("LIVE_PRINT_LENGTH says how many by default", got == "[0 1 2 3 4 … 245 more]", got)
            got = client.eval("(many)", ns="app", **{"print-length": 2}).get("value", "")
            check("and an eval's print-length still says how many", got == "[0 1 … 248 more]", got)
            client.close()
        finally:
            program.kill()
            program.wait()

        program = start(LIVE_PRINT_LENGTH="lots")
        try:
            program.wait(timeout=20)
            err = program.stderr.read()
            check("a LIVE_PRINT_LENGTH that is not a number stops the program, saying so",
                  program.returncode != 0 and "LIVE_PRINT_LENGTH is a number" in err, (program.returncode, err))
        finally:
            if program.poll() is None:
                program.kill()
                program.wait()

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
