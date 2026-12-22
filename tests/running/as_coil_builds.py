#!/usr/bin/env python3
"""What Coil builds, live builds, and it runs as it does plainly (research round 72,
live-research's r72/cases, from Coil's own test programs): labelled loops, and the
regexes whose macro writes one, tail calls as deep as a loop is long, `out` parameters,
packs, `nonnull` fields, methods with a calling convention or `:inline`, storage that starts with a function's address,
functions given to C, an impl of an alias of a trait, and what follows a struct's
fields. Each program is built plainly and live, run, and its output compared; then it is
edited as it runs.

    tests/running/as_coil_builds.py [NAME…]     (compiler from $COIL, else `coil`)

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


HEAD = """(module app)
(import "coil.io" :use *)
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.time" :as time)
(import "coil.var" :use *)
"""

MANY = " ".join(f"v{i} (<< (primitive/load (primitive/index q {i})) {i + 1})" for i in range(14))

# name, the program but for its `main`, what is printed, then the edits: each what is sent, what its
# answer has in it, what is asked after it, and what that is
CASES = [
    ("a labelled loop", """(defn f [(n i64)] (-> i64) (let [(mut i) 0] (loop :outer (set! i (+ i 1)) (loop (if (> i n) (break :outer) (continue :outer)))) i))""",
     "(f 5)", [("(defn f [(n i64)] (-> i64) (let [(mut i) 0] (loop :a (loop :b (set! i (+ i 2)) (if (> i n) (break :a) (continue :b)))) i))", "(redefined f)", "(f 9)", "10")]),
    ("a deep tail recursion", """(defn down [(n i64) (acc i64)] (-> i64) (if (= n 0) acc (down (- n 1) (+ acc 1))))
(defn odd [(n i64)] (-> i64) (if (= n 0) 0 (even (- n 1))))
(defn even [(n i64)] (-> i64) (if (= n 0) 1 (odd (- n 1))))
(defn deep [] (-> i64) (+ (* 10 (down 3000000 0)) (even 3000000)))""", "(deep)",
     [("(defn down [(n i64) (acc i64)] (-> i64) (if (= n 0) acc (down (- n 1) (+ acc 2))))", "(redefined down)", "(deep)", "60000001"),
      ("(defn odd [(n i64)] (-> i64) (if (= n 0) 5 (even (- n 1))))", "(redefined odd)", "(even 3000001)", "5")]),
    # more values at once than there are registers, in a function that calls nothing: as built, and as
    # an edit compiles it (cn7br8rb7hz: an edit's gave others, without a word, up to 3d147d07)
    ("many values at once", """(def cells (Var :cell (primitive/alloc-static (array i64 32))))
(defn at [] (-> (ptr i64)) (primitive/cast (ptr i64) (.cell cells)))
(defn all [(q (ptr i64))] (-> i64) (let [MANY] (| (| (| (| (| (| (| (| (| (| (| (| (| v0 v1) v2) v3) v4) v5) v6) v7) v8) v9) v10) v11) v12) v13)))
(defn ones [] (-> i64) (for [i (range 0 32)] (primitive/store! (primitive/index (at) i) 1)) (all (at)))""".replace("MANY", MANY), "(ones)",
     [("(defn all [(q (ptr i64))] (-> i64) (let [" + MANY + "] (+ (+ (+ (+ (+ (+ (+ (+ (+ (+ (+ (+ (+ v0 v1) v2) v3) v4) v5) v6) v7) v8) v9) v10) v11) v12) v13)))", "(redefined all)", "(ones)", "32766"),
      ("(defn all [(q (ptr i64))] (-> i64) (let [" + MANY + "] (+ 1 (| (| (| (| (| (| (| (| (| (| (| (| (| v0 v1) v2) v3) v4) v5) v6) v7) v8) v9) v10) v11) v12) v13))))", "(redefined all)", "(ones)", "32767")]),
    ("a regex", """(import "coil.regex" :as regex)
(defn bot? [(agent (slice u8))] (-> bool) (regex/is-match? "bot|crawl" agent))""", '(bot? "a crawler")',
     [('(defn bot? [(agent (slice u8))] (-> bool) (regex/is-match? "spider" agent))', "(redefined bot?)", '(bot? "a spider")', "true")]),
    ("an out parameter", """(defstruct Leaf [(value i64)])
(impl Drop Leaf (drop [(self (mut Leaf))] (-> void) (do (println "drop {}" (.value self)) (do))))
(defn fill [(slot (out Leaf)) (v i64)] (-> void) (set! slot (Leaf :value v)))
(defn consume [(l Leaf)] (-> i64) (.value l))
(defn show [] (-> i64) (let [(mut l) (Leaf :value 1) a (consume l)] (fill (mut l) 4) (+ a (.value l))))""", "(show)",
     [("(defn consume [(l Leaf)] (-> i64) (* 10 (.value l)))", "(redefined consume)", "(show)", "14"),
      ("(defn fill [(slot (out Leaf)) (v i64)] (-> void) (set! slot (Leaf :value (+ v 1))))", "ERR not-implemented", "(show)", "14")]),
    ("a pack of parameters", """(defn add2 :cc (cc/NativeCc::C) [(a i64) (b i64)] (-> i64) (+ a b))
(defn relay [Args... R] [(f (fnptr (cc/NativeCc::C) [Args...] R)) (args Args...) ...] (-> R) (call-ptr f args...))
(defn both [] (-> i64) (relay (fnptr-of add2) 3 4))""", "(both)",
     [("(defn both [] (-> i64) (relay (fnptr-of add2) 30 4))", "(redefined both)", "(both)", "34")]),
    ("a nonnull field", """(defstruct Cell [(v i64)])
(def there (var-static Cell (Cell :v 5)))
(defstruct Own [(p (nonnull Cell)) (n i64)])
(def own (Var :cell (primitive/alloc-static Own)))
(defn fill! [] (-> i64) (primitive/store! (.cell own) (Own :p (primitive/cast (nonnull Cell) (.cell there)) :n 1)) 0)
(defn held [] (-> i64) (.v (load (primitive/field (.cell own) p))))
(defn show [] (-> i64) (do (fill!) (held)))""", "(show)",
     [("(defstruct Cell [(a i64 :default 9) (b i64 :default 8) (v i64)])", "(changed Cell)", "(held)", "5"),
      ("(do (primitive/store! (primitive/field (.cell there) v) 6) 0)", "0", "(held)", "6"),
      ("(defstruct Own [(m i64 :default 2) (p (nonnull Cell)) (n i64)])", "(changed Own)", "(+ (held) (.m (.cell own)))", "8")]),
    ("a method with a calling convention", """(deftrait Widen [Self] (widen :cc (cc/NativeCc::C) [(x Self)] (-> i64)) (twice [(x Self)] (-> i64)))
(impl Widen i32 (widen :cc (cc/NativeCc::C) [(x i32)] (-> i64) (cast i64 x)) (twice [(x i32)] (-> i64) (* 2 (cast i64 x))))
(defn show [] (-> i64) (+ (widen (: 7 i32)) (twice (: 7 i32))))""", "(show)",
     [("(impl Widen i32 (widen :cc (cc/NativeCc::C) [(x i32)] (-> i64) (cast i64 x)) (twice [(x i32)] (-> i64) (* 3 (cast i64 x))))", "(redefined twice)", "(show)", "28"),
      ("(impl Widen i32 (widen :cc (cc/NativeCc::C) [(x i32)] (-> i64) (+ 1 (cast i64 x))) (twice [(x i32)] (-> i64) (* 3 (cast i64 x))))", "ERR not-implemented", "(show)", "28")]),
    ("an inline method", """(defstruct P [(x i64)])
(impl P (dbl :inline (Always) [(self (ptr P))] (-> i64) (* 2 (.x self))))
(defn show [] (-> i64) (let [(mut p) (P :x 4)] (dbl (mut p))))""", "(show)",
     [("(impl P (dbl :inline (Always) [(self (ptr P))] (-> i64) (* 3 (.x self))))", "(redefined dbl)", "(show)", "12"),
      ("(impl P (dbl [(self (ptr P))] (-> i64) (* 5 (.x self))))", "(redefined dbl)", "(show)", "20")]),
    ("storage that starts with a function's address", """(defn answer [] (-> i64) 42)
(defn cell [] (-> (ptr (ptr i8))) (let [c (primitive/alloc-static (ptr i8) (primitive/cast (ptr i8) (fnptr-of answer)))] c))
(defn set-it! [] (-> i64) (primitive/store! (cell) (primitive/cast (ptr i8) 77)) 0)
(defn held? [] (-> bool) (= (cast i64 (load (cell))) 77))
(defn show [] (-> bool) (!= (cast i64 (load (cell))) 0))""", "(show)",
     [("(set-it!)", "0", "(held?)", "true"),
      ("(defn cell [] (-> (ptr (ptr i8))) (let [c (primitive/alloc-static (ptr i8) (primitive/cast (ptr i8) (fnptr-of answer)))] (do 0 c)))",
       "(redefined cell)", "(held?)", "true")]),
    ("functions given to C", """(defstruct Tagged [(tag i32) (p i64)])
(defn tagged [(k i64) (t Tagged)] (-> i64) (+ k (cast i64 (.tag t)) (.p t)))
(defn plain [(k i64) (n i64)] (-> i64) (+ k n))
(export-c [tagged :as "test_tagged"] [plain :as "test_plain"])
(defn call-plain [(f (ptr i8))] (-> i64) (primitive/call-ptr (primitive/cast (fnptr (cc/NativeCc::C) [i64 i64] i64) f) 100 9))
(defn call-tagged [(f (ptr i8))] (-> i64) (primitive/call-ptr (primitive/cast (fnptr (cc/NativeCc::C) [i64 Tagged] i64) f) 100 (Tagged :tag 7 :p 9)))
(defn show [] (-> i64) (+ (call-plain (primitive/cast (ptr i8) (fnptr-of plain))) (+ (* 1000 (call-tagged (primitive/cast (ptr i8) (fnptr-of tagged))))
                          (tagged 1 (Tagged :tag 1 :p 1)))))""", "(show)",
     [("(defn plain [(k i64) (n i64)] (-> i64) (- k n))", "(redefined plain)", "(show)", "116094"),
      ("(defn tagged [(k i64) (t Tagged)] (-> i64) 0)", "ERR not-implemented", "(show)", "116094")]),
    ("an impl of an alias of a trait", """(deftrait Tally [Self] (tally [(self (ptr Self))] (-> i64)))
(defalias Tl Tally)
(defalias T2 Tl)
(defstruct Dog [(age i64)])
(defstruct Cat [(lives i64)])
(impl Tl Dog (tally [(self (ptr Dog))] (-> i64) (.age self)))
(impl T2 Cat (tally [(self (ptr Cat))] (-> i64) (.lives self)))
(defn via [(t (dyn Tl))] (-> i64) (tally t))
(defn show [] (-> i64) (let [(mut d) (Dog :age 3) (mut c) (Cat :lives 9)] (+ (* 10 (via (mut d))) (Tl::tally (mut c)))))""", "(show)",
     [("(impl Tl Dog (tally [(self (ptr Dog))] (-> i64) (+ 1 (.age self))))", "(redefined tally)", "(show)", "49"),
      ("(impl Tally Dog (tally [(self (ptr Dog))] (-> i64) (+ 2 (.age self))))", "(redefined tally)", "(show)", "59")]),
    ("what follows a struct's fields", """(defstruct W [(x i32)] :align 16)
(defstruct V [T] [(x T)] [(y i64)])
(def w (var-static W (W :x 3)))
(defn show [] (-> i64) (+ (cast i64 (sizeof W)) (+ (cast i64 (sizeof (V i32))) (cast i64 (.x (.cell w))))))""", "(show)",
     [("(defstruct W [(x i32) (z i64 :default 4)] :align 16)", "(changed W)", "(+ (cast i64 (.x (.cell w))) (.z (.cell w)))", "7")]),
]


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what, flush=True)
        if not ok:
            print(f"     got {str(seen)[-1200:]!r}", flush=True)
            failures.append(what)

    chosen = sys.argv[1:]
    for name, program, shown, edits in CASES:
        if chosen and not any(c in name for c in chosen):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            body = HEAD + program + f'''
(defn* main [] (-> i64)
  (println "{{}}" {shown})
  LOOP
  0)
'''
            for kind in ("plain", "live"):
                (work / kind).mkdir()
            (work / "plain/app.coil").write_text(body.replace("LOOP", ""))
            (work / "live/app.coil").write_text(
                body.replace("(module app)\n", '(module app)\n(import "live")\n(import "live.nrepl")\n')
                    .replace("  (println", '  (live/start-nrepl! "127.0.0.1" 0)\n  (println')
                    .replace("LOOP", "(loop (match (time/Duration::millis 10) (Ok [d] (time/sleep d)) (Err [_] 0)))"))
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:.", LIVE_WATCH="0")
            plain = subprocess.run([COIL, "run", "app.coil"], cwd=work / "plain", env=env, capture_output=True, text=True, timeout=600)
            live = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"], cwd=work / "live",
                                  env=env, capture_output=True, text=True, timeout=900)
            check(f"{name}: it builds, plainly and live", plain.returncode == 0 and live.returncode == 0,
                  (plain.stderr if plain.returncode else "") + live.stdout + live.stderr)
            if plain.returncode or live.returncode:
                continue
            out = open(work / "live/out", "w")
            running = subprocess.Popen([str(work / "live/app")], cwd=work / "live", env=env, stdout=out, stderr=subprocess.DEVNULL)
            try:
                port = work / "live/.nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=60)

                def value(code: str) -> str:
                    r = client.eval(code, ns="app")
                    return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

                last = plain.stdout.split("\n")[-2]
                check(f"{name}: it runs as it does plainly", value(shown) == last, (value(shown), plain.stdout))
                r = client.request(op="sync")
                check(f"{name}: its file has nothing to save", r.get("value") == "()", r)
                for sent, said, asked, want in edits:
                    answer = value(sent)
                    seen = value(asked)
                    check(f"{name}: {sent[:60]}", said in answer and seen == want, (answer, seen))
                # and by saves: what each of those edits made of the file, one form at a time
                file = work / "live/app.coil"
                forms = [(s, a) for s, a, _, _ in edits if s.startswith(("(defn ", "(impl ", "(defstruct "))]
                if forms:
                    sent, answer = forms[0]
                    head = " ".join(sent.split()[:3 if sent.startswith("(impl ") else 2])
                    lines = file.read_text().split("\n")
                    at = [k for k, line in enumerate(lines) if line.startswith(head + " ")]
                    if len(at) == 1:
                        lines[at[0]] = sent
                        file.write_text("\n".join(lines))
                        said = client.request(op="sync").get("value", "")
                        check(f"{name}: the first by a save, as the program has others since", "rejected" not in said and "not-implemented" not in said, said)
                check(f"{name}: the program goes on", running.poll() is None, running.poll())
                client.close()
            finally:
                running.kill()
                running.wait()
    print(f"as coil builds: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
