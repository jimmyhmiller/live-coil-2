#!/usr/bin/env python3
"""A constant has the value its source gives it, whatever it is computed from
(research round 70): another constant's new value is followed, in what the
constant is written with and in what its compile-time code calls, however far;
and a constant that begins to call something an edit defines again is computed
with what the edit gave it.

Each program is built, changed, and asked for what its constants are; what is
wanted is what a build of the new files says. By a save and by an eval of the
forms that changed. A save after it says `()`: the program is its files.

    tests/running/constants.py [PART-OF-A-NAME…]   (compiler from $COIL, else `coil`)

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

HEAD = '(module app)\n(import "live")\n(import "live.nrepl")\n(import "coil.time" :as time)\n'
MAIN = """
(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop (match (time/Duration::millis 20) (Ok [d] (time/sleep d)) (Err [_] 0)))
  0)
"""

K, K2 = "(const K 5)", "(const K 6)"
G = "(defn g [(n i64)] (-> i64) (+ n K))"
KF, KF2 = "(defn kf [(n i64)] (-> i64) (* n 2))", "(defn kf [(n i64)] (-> i64) (* n 3))"
UTIL = '(import "app.util" :as util)'

# name, the lines of app.coil, {a line: what it becomes}, {what is asked: what it is then};
# then what the other module has and becomes, when there is one
CASES = [
    ("written with it", [K, "(const C (+ K 1))"], {K: K2}, {"C": "7"}),
    ("written with it, twice over", [K, "(const C (+ K 1))", "(const D (* C 10))"], {K: K2}, {"D": "70", "C": "7"}),
    ("at compile time", [K, "(const C (comptime (+ K 1)))"], {K: K2}, {"C": "7"}),
    ("through a function", [K, G, "(const C (comptime (g 4)))"], {K: K2}, {"C": "10"}),
    ("through a generic function", [K, "(defn g [T] [(x T) (n i64)] (-> i64) (+ n K))", "(const C (comptime (g 1.5 4)))"],
     {K: K2}, {"C": "10"}),
    ("through a method", [K, "(defstruct D [(a i64)])", "(impl D (m [(self (ptr D)) (n i64)] (-> i64) (+ n K)))",
                          "(defn h [(n i64)] (-> i64) (let [(mut d) (D :a 1)] (m (mut d) n)))", "(const C (comptime (h 4)))"],
     {K: K2}, {"C": "10"}),
    ("a method defined again", [K, "(defstruct D [(a i64)])", "(impl D (m [(self (ptr D)) (n i64)] (-> i64) (+ n K)))",
                                "(defn h [(n i64)] (-> i64) (let [(mut d) (D :a 1)] (m (mut d) n)))", "(const C (comptime (h 4)))"],
     {"(impl D (m [(self (ptr D)) (n i64)] (-> i64) (+ n K)))": "(impl D (m [(self (ptr D)) (n i64)] (-> i64) (* n K)))"},
     {"C": "20"}, "save"),
    ("through a macro", ['(import "app.util" :use [with-four])', K, G, "(const C (comptime (with-four g)))"], {K: K2}, {"C": "10"}, "both",
     "(export with-four)\n(defn with-four [(f Code)] (-> Code) `(~f 4))", None),
    ("what it is computed from is computed", [KF, "(const K (comptime (kf 5)))", G, "(const C (comptime (g 4)))", "(const D (+ C 1))"],
     {KF: KF2}, {"K": "15", "C": "19", "D": "20"}, "save"),
    # D is computed from C and from kf itself: after C, once, or it would divide by zero
    ("each after what it is computed from",
     [KF, "(const K (comptime (kf 5)))", G, "(const C (comptime (g 4)))",
      "(defn part [] (-> i64) (/ 100 (- (+ C 1) (kf 5))))", "(const D (comptime (part)))"],
     {KF: KF2}, {"C": "19", "D": "20"}, "save"),
    ("one begins to call what changes", [KF, "(const C 3)"], {KF: KF2, "(const C 3)": "(const C (comptime (kf 5)))"}, {"C": "15"}),
    ("one begins to call what is recompiled", [K, G, "(const C 3)"], {K: K2, "(const C 3)": "(const C (comptime (g 4)))"}, {"C": "10"}),
    ("one begins to call something new", [KF, "(const C 3)"],
     {KF: KF2 + "\n(defn new [] (-> i64) (kf 7))", "(const C 3)": "(const C (comptime (new)))"}, {"C": "21"}),
    ("one begins to call through a macro", ['(import "app.util" :use [with-five])', KF, "(const C 3)"],
     {KF: KF2, "(const C 3)": "(const C (comptime (with-five kf)))"}, {"C": "15"}, "both",
     "(export with-five)\n(defn with-five [(f Code)] (-> Code) `(~f 5))", None),
    ("both change", [K, "(const C (+ K 1))"], {K: K2, "(const C (+ K 1))": "(const C (+ K 2))"}, {"C": "8"}),
    ("both change, the reader first", ["(const C (+ K 1))", K], {K: K2, "(const C (+ K 1))": "(const C (+ K 2))"}, {"C": "8"}),
    ("two it is written with", [K, "(const J 1)", "(const C (+ K J))"], {K: K2, "(const J 1)": "(const J 2)"}, {"C": "8"}),
    ("in another module", [UTIL, "(defn g [(n i64)] (-> i64) (+ n util/K))", "(const C (comptime (g 4)))", "(const E (+ util/K 1))"],
     {}, {"C": "10", "E": "7"}, "both", "(const K 5)", "(const K 6)"),
    ("across modules, and back through a function", [UTIL, "(const C (comptime (util/g 4)))", "(const D (comptime (+ C util/L)))"],
     {}, {"C": "19", "util/L": "16", "D": "35"}, "save",
     KF + "\n(const K (comptime (kf 5)))\n(const L (comptime (g 1)))\n" + G,
     KF2 + "\n(const K (comptime (kf 5)))\n(const L (comptime (g 1)))\n" + G),
    # what each is computed from is known once it is compiled, after the type has landed
    ("ones that begin to be computed, with a type",
     [KF, "(defstruct P [(a i64)])", "(defn size [] (-> i64) (cast i64 (sizeof P)))", "(const K (comptime (kf 5)))",
      "(defn h [] (-> i64) (+ E K))", "(const C 3)", "(const E 4)", G],
     {KF: KF2, "(defstruct P [(a i64)])": "(defstruct P [(a i64) (b i64 :default 0)])",
      "(const C 3)": "(const C (comptime (h)))", "(const E 4)": "(const E (comptime (+ (g 4) (size))))"},
     {"K": "15", "E": "35", "C": "50"}, "save"),
    ("in a function's own code", [KF, "(defn r [] (-> i64) (comptime (kf 5)))"], {KF: KF2}, {"(r)": "15"}, "save"),
    ("in a function's own code, from a constant", [K, "(defn r [] (-> i64) (comptime (+ K 1)))"], {K: K2}, {"(r)": "7"}),
    ("in a function's own code, from a constant through a function", [K, G, "(defn r [] (-> i64) (comptime (g 4)))"],
     {K: K2}, {"(r)": "10"}),
    ("in a function's own code, which begins to be", [KF, "(defn r [] (-> i64) 3)"],
     {KF: KF2, "(defn r [] (-> i64) 3)": "(defn r [] (-> i64) (comptime (kf 5)))"}, {"(r)": "15"}),
    ("a constant from a function with something computed in it",
     [KF, "(defn r [] (-> i64) (comptime (kf 5)))", "(const C (comptime (r)))", "(const D (+ C 1))"], {KF: KF2},
     {"(r)": "15", "C": "15", "D": "16"}, "save"),
    ("a function from a constant from a function",
     [KF, "(const K (comptime (kf 5)))", G, "(defn r [] (-> i64) (comptime (g 4)))", "(const C (comptime (+ (r) (kf 1))))"], {KF: KF2},
     {"K": "15", "(r)": "19", "C": "22"}, "save"),
    ("in a method's own code",
     [KF, "(defstruct D [(a i64)])", "(impl D (m [(self (ptr D))] (-> i64) (comptime (kf 5))))",
      "(defn h [] (-> i64) (let [(mut d) (D :a 1)] (m (mut d))))", "(const C (comptime (h)))"], {KF: KF2}, {"(h)": "15", "C": "15"}, "save"),
    ("in a generic function's own code",
     [KF, "(defn r [T] [(x T)] (-> i64) (comptime (kf 5)))", "(defn h [] (-> i64) (r 1.5))"], {KF: KF2}, {"(h)": "15"}, "save"),
    ("a type's size in a function's own code, through a function",
     ["(defstruct P [(a i64)])", "(defn size [] (-> i64) (cast i64 (sizeof P)))", "(defn r [] (-> i64) (comptime (size)))"],
     {"(defstruct P [(a i64)])": "(defstruct P [(a i64) (b i64 :default 0)])"}, {"(r)": "16"}),
    ("in a function of another module", [UTIL, "(defn r [] (-> i64) (comptime (util/kf 5)))", "(const C (comptime (util/q)))"], {},
     {"(r)": "15", "(util/q)": "15", "C": "15"}, "save",
     KF + "\n(defn q [] (-> i64) (comptime (kf 5)))", KF2 + "\n(defn q [] (-> i64) (comptime (kf 5)))"),
    # a function that computed something and does not, as what it was computed from is laid
    # out anew: its mark is no global, and was visited as one (research round 71)
    ("a function that computes something no more, with a type and a global of it",
     ['(import "coil.var" :use [var-static])', "(defn rd [(i i64)] (-> i64) (+ i (comptime (let [(mut h) (P :a 1 :b 2)] (base (mut h))))))",
      "(def gl (var-static P (P :a 31 :b 32)))", "(defn mix [(i i64)] (-> i64) (sum (mk2 i)))", "(const K (comptime (kf 5)))",
      "(const C3 (comptime (mix 4)))", "(defn mk [(i i64)] (-> P) (P :a (+ i 1) :b (+ i K)))",
      "(defn base [(p (ptr P))] (-> i64) (+ 500 (+ (* 10 (.a p)) (.b p))))", "(defstruct P [(a i64) (b i64)])",
      "(const C1 (comptime (let [(mut h) (P :a 1 :b 2)] (base (mut h)))))", "(defn mk2 [(i i64)] (-> P) (mk (+ i 10)))", "(const C2 (+ C1 1))",
      KF, "(defn sum [(p P)] (-> i64) (+ (* 100 (.a p)) (.b p)))"],
     {"(const K (comptime (kf 5)))": "(const K (comptime (kf 6)))", "(defstruct P [(a i64) (b i64)])": "(defstruct P [(a i64) (b i64) (c i64 :default 5)])",
      "(defn rd [(i i64)] (-> i64) (+ i (comptime (let [(mut h) (P :a 1 :b 2)] (base (mut h))))))": "(defn rd [(i i64)] (-> i64) (+ i (+ C2 C3)))"},
     {"K": "12", "C3": "1526", "(rd 1)": "2040"}, "save"),
    ("a type's size through a function", ["(defstruct P [(a i64)])", "(defn size [] (-> i64) (cast i64 (sizeof P)))", "(const C (comptime (size)))"],
     {"(defstruct P [(a i64)])": "(defstruct P [(a i64) (b i64 :default 0)])"}, {"C": "16"}, "save"),
]


class Program:
    def __init__(self, work: Path, files: dict):
        self.work = work
        for name, text in files.items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(text)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        built = subprocess.run([COIL, "build", "app.coil", "-o", "program", "--emit-state", "program.state"], cwd=work, env=env,
                               capture_output=True, text=True, timeout=900)
        self.why = "" if built.returncode == 0 else built.stdout + built.stderr
        self.process = None
        if self.why:
            return
        self.errors = (work / "stderr.txt").open("w")
        self.process = subprocess.Popen([str(work / "program")], cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=self.errors)
        port = work / ".nrepl-port"
        for _ in range(400):
            if port.exists() and port.read_text().strip():
                break
            time.sleep(0.05)
        self.client = nrepl.Client(int(port.read_text()), timeout=120)

    def value(self, code: str, ns: str = "app") -> str:
        r = self.client.eval(code, ns=ns)
        return " ".join((r.get("value") or "ERR " + r.get("err", "")).split())

    def sync(self) -> str:
        return " ".join(str(self.client.request(op="sync").get("value", "")).split())

    def stop(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.wait()


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[:1500]!r}", flush=True)
            failures.append(what)

    chosen = sys.argv[1:]

    def wanted(name: str) -> bool:
        return not chosen or any(c in name for c in chosen)

    def program(lines, util=None):
        tmp = tempfile.TemporaryDirectory()
        files = {"app.coil": HEAD + "\n".join(lines) + "\n" + MAIN}
        if util is not None:
            files["app/util.coil"] = '(module app.util)\n(import "live")\n' + util + "\n"
        p = Program(Path(tmp.name).resolve(), files)
        p.tmp = tmp
        return p

    for name, lines, changes, values, *more in CASES:
        if not wanted(name):
            continue
        ways = ["save", "eval"] if not more or more[0] == "both" else [more[0]]
        util, util_after = (more[1], more[2]) if len(more) > 2 else (None, None)
        reads = [f"(defn read-{i} [] (-> i64) {v})" for i, v in enumerate(values)]
        for way in ways:
            p = program(lines + reads, util)
            try:
                if p.why:
                    check(f"{name} ({way}): it builds", False, p.why)
                    continue
                app = p.work / "app.coil"
                text = app.read_text()
                for before, after in changes.items():
                    assert before in text, before
                    text = text.replace(before, after, 1)
                app.write_text(text)
                if util_after is not None:
                    (p.work / "app/util.coil").write_text('(module app.util)\n(import "live")\n' + util_after + "\n")
                if way == "save":
                    said = p.sync()
                elif util_after is not None:
                    said = p.value(util_after, ns="app.util")
                else:
                    said = p.value("\n".join(changes[x] for x in lines if x in changes))
                seen = {v: p.value(f"(read-{i})") for i, v in enumerate(values)}
                check(f"{name} ({way})", seen == values, (said, seen))
                if way == "save":
                    again = p.sync()
                    check(f"{name}: a save after it has nothing to do", again == "()", again)
            finally:
                p.stop()

    if wanted("made from it"):
        # a type made from a constant computed from it: refused, and nothing changes
        p = program([K, "(const N (+ K 1))", "(defstruct Buf [(xs (array i64 N)) (tag i64)])",
                     "(defn size [] (-> i64) (cast i64 (sizeof Buf)))", "(defn k [] (-> i64) K)"])
        try:
            check("made from it: it builds", not p.why, p.why)
            said = p.value(K2)
            check("a constant that the length of a struct's array is computed from is refused, naming both",
                  "ERR" in said and "app.N" in said and "app.Buf" in said, said)
            check("and nothing of it has landed", (p.value("(k)"), p.value("N"), p.value("(size)")) == ("5", "6", "56"),
                  (p.value("(k)"), p.value("N"), p.value("(size)")))
        finally:
            p.stop()

    if wanted("function alone"):
        # an eval of the function alone leaves the constant ("Keeps old value"); sent
        # after it, it is computed again, and so is what is computed from it
        p = program([KF, "(const K (comptime (kf 5)))", G, "(const C (comptime (g 4)))"])
        try:
            check("function alone: it builds", not p.why, p.why)
            said = p.value(KF2)
            check("an eval of the function alone keeps the constants' values", (p.value("K"), p.value("C")) == ("10", "14"), said)
            said = p.value("(const K (comptime (kf 5)))")
            check("the constant sent after it is computed again, with what is computed from it",
                  (p.value("K"), p.value("C")) == ("15", "19"), (said, p.value("K"), p.value("C")))
        finally:
            p.stop()

    if wanted("panics"):
        # what is computed from it cannot be: the reply says so, and it is computed once it can
        p = program([K, "(defn g [(n i64)] (-> i64) (if (> K 5) (panic \"too big\") (+ n K)))", "(const C (comptime (g 4)))"])
        try:
            check("panics: it builds", not p.why, p.why)
            said = p.value(K2)
            check("one that cannot be computed from the new value keeps its own, and the reply says so",
                  "not-computed-again" in said and " C)" in said and (p.value("K"), p.value("C")) == ("6", "9"),
                  (said, p.value("K"), p.value("C")))
            said = p.value("(const K 4)")
            check("and it is computed with a value it can be", (p.value("K"), p.value("C")) == ("4", "8"),
                  (said, p.value("K"), p.value("C")))
        finally:
            p.stop()

    if wanted("each other"):
        # two computed from each other, which an edit can make and no build has: it ends
        p = program([K, G, "(const C (comptime (g 4)))", "(defn h [] (-> i64) 1)"])
        try:
            check("each other: it builds", not p.why, p.why)
            said = p.value("(defn h [] (-> i64) (+ C 1))\n(const K (comptime (h)))")
            p.client.socket.settimeout(60)
            check("two constants computed from each other are answered", p.value("(+ 1 2)") == "3", said)
            said = p.value("(defn h [] (-> i64) (+ C 2))\n(const K (comptime (h)))")
            check("and so is an edit of what they are computed with", p.value("(+ 1 2)") == "3", said)
            said = p.value("(const K 5)")
            check("and one of them written out is right, with the other", (p.value("K"), p.value("C")) == ("5", "9"),
                  (said, p.value("K"), p.value("C")))
        finally:
            p.stop()

    print(f"constants: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
