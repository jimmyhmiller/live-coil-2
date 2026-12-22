#!/usr/bin/env python3
"""What a `defn*` calls is the newest function with the types it was compiled
for (coexist §18.2), whatever edits its name has had (research round 57). The
program's `main` is compiled once, and each of these was silent: the loop went
on in the function as it was, for good.

- a function deleted and put back, by a sync or an eval, as it was or not;
- one whose parameter is given another name, or whose types are changed and
  changed back;
- the same of a method, of a function of another module, of a generic, and of
  one a function value was made of;
- a function deleted or given other types is compiled again when what it reads
  is laid out anew: the loop reads the program's values, not where they were;
- one that then no longer checks is paused, and the edit says who still calls
  it; defined with those types again, its callers go on;
- one nothing calls any more is not said to be paused, and an edit that lands
  whole lands.

    tests/running/versions.py         (compiler from $COIL, else `coil`)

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

SAY = "(defn say [] (-> i64) (primitive/store! (.cell seen) (.y (.cell p))) 0)"
LAID_OUT = "(defstruct P [(z i64 :default 77) (x i64) (y i64)])"
WITHOUT_Y = "(defstruct P [(x i64)])\n(def p (var-static P (P :x 1)))"

HELP = """(module help)

(defn far [(a i64)] (-> i64) (+ a 1000))
"""

APP = f"""(module app)
(import "live")
(import "live.nrepl")
(import "coil.time" :as time)
(import "coil.primitive" :as primitive)
(import "coil.cc" :as cc)
(import "coil.var" :use [Var var-static])
(import "help" :use [far])

(defstruct P [(x i64) (y i64)])
(def p (var-static P (P :x 1 :y 2)))
(defstruct Q [(x i64) (y i64)])
(def q (var-static Q (Q :x 1 :y 2)))
(def seen (var-static i64 0))
(def took (var-static i64 0))
(def summed (var-static i64 0))
(def gone-far (var-static i64 0))
(def picked (var-static i64 0))
(def turns (var-static i64 0))

(defn one [(a i64)] (-> i64) (+ a 1))
(defn held [(a i64)] (-> i64) (+ a 100))
(def fn-held (var-static (fnptr (cc/NativeCc::C) [i64] i64) (primitive/fnptr-of one)))
(impl Q
  (sum [(v (ptr Q))] (-> i64) (+ (.x v) (.y v)))
  (dif [(v (ptr Q))] (-> i64) (- (.x v) (.y v))))
(defn pick [T] [(a T) (b T)] (-> T) a)
{SAY}
(defn take [(a i64)] (-> i64) (primitive/store! (.cell took) (+ a 10)) 0)

(defn* main [] (-> i64)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (live/steady
      (do
        (say)
        (take 1)
        (primitive/store! (.cell summed) (Q::sum (.cell q)))
        (primitive/store! (.cell gone-far) (far 1))
        (primitive/store! (.cell picked) (pick 5 6))
        (primitive/store! (.cell turns) (+ 1 (primitive/load (.cell turns))))))
    (match (time/Duration::millis 2)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


def main() -> int:
    failures = []

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        app, helper = work / "app.coil", work / "help.coil"
        app.write_text(APP)
        helper.write_text(HELP)
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
        build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=900)
        if build.returncode != 0:
            print(f"FAIL the program builds\n{build.stdout}{build.stderr}")
            return 1

        class Program:
            def __init__(self, what: str) -> None:
                self.what = what
                app.write_text(APP)
                helper.write_text(HELP)
                port = work / ".nrepl-port"
                port.unlink(missing_ok=True)
                self.log = open(work / "stderr.txt", "w")
                self.process = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                                stdout=subprocess.DEVNULL, stderr=self.log)
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                self.client = nrepl.Client(int(port.read_text().strip()), timeout=120)

            def __enter__(self) -> "Program":
                return self

            def __exit__(self, kind, error, _trace) -> bool:
                if kind is not None:
                    self.check(f"goes through ({error!r})", False, (work / "stderr.txt").read_text()[-600:])
                self.process.kill()
                self.process.wait()
                self.log.close()
                return kind is not None and issubclass(kind, (OSError, EOFError, TimeoutError))

            def check(self, what: str, ok: bool, seen) -> None:
                print(("ok   " if ok else "FAIL ") + self.what + ": " + what)
                if not ok:
                    print(f"     got {str(seen)[-1200:]!r}")
                    failures.append(what)

            def value(self, code: str, ns: str = "app") -> str:
                r = self.client.eval(code, ns=ns)
                return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

            def lands(self, code: str, said: str, ns: str = "app") -> str:
                got = self.value(code, ns)
                self.check(f"{said} is said", said in got and not got.startswith("ERR"), got)
                return got

            def sync(self) -> str:
                return self.client.request(op="sync").get("value", "")

            def loop(self, name: str, wanted: int) -> None:
                """The loop comes to store WANTED in the global NAME."""
                deadline = time.monotonic() + 10
                got = ""
                while got != str(wanted) and time.monotonic() < deadline:
                    time.sleep(0.02)
                    got = self.value(f"(primitive/load (.cell {name}))")
                self.check(f"the loop has {name} {wanted}", got == str(wanted), got)

            def turning(self, wanted: bool) -> None:
                """Whether the loop goes on turning."""
                time.sleep(0.2)
                before = int(self.value("(primitive/load (.cell turns))"))
                deadline = time.monotonic() + (10 if wanted else 0.5)
                now = before
                while now == before and time.monotonic() < deadline:
                    time.sleep(0.05)
                    now = int(self.value("(primitive/load (.cell turns))"))
                self.check("the loop goes on" if wanted else "the loop waits", (now != before) == wanted, (before, now))

        with Program("cut from the file and pasted back") as p:
            p.loop("seen", 2)
            app.write_text(APP.replace(SAY, ""))
            said = p.sync()
            p.check("(deleted say) is said", said == "((deleted say))", said)
            p.turning(True)
            app.write_text(APP.replace("(.y (.cell p))", "(+ 10 (.y (.cell p)))"))
            said = p.sync()
            p.check("(defined say) is said", said == "((defined say))", said)
            p.loop("seen", 12)
            app.write_text(APP.replace("(.y (.cell p))", "(+ 20 (.y (.cell p)))"))
            said = p.sync()
            p.check("(redefined say) is said", said == "((redefined say))", said)
            p.loop("seen", 22)

        with Program("a parameter given another name") as p:
            p.loop("took", 11)
            p.lands("(defn take [(b i64)] (-> i64) (primitive/store! (.cell took) (+ b 20)) 0)", "(retyped take)")
            p.loop("took", 21)
            p.lands("(defn take [(b i64)] (-> i64) (primitive/store! (.cell took) (+ b 30)) 0)", "(redefined take)")
            p.loop("took", 31)
            p.check("and is named so by a caller", p.value("(take :b 5)") == "0", p.value("(take :b 5)"))

        with Program("given other types and then the types it had") as p:
            p.loop("took", 11)
            p.lands("(defn take [(a i64) (b i64)] (-> i64) (primitive/store! (.cell took) (+ a b)) 0)",
                    "(retyped take)")
            p.turning(True)
            p.loop("took", 11)
            p.lands("(defn take [(b i64)] (-> i64) (primitive/store! (.cell took) (+ b 20)) 0)", "(retyped take)")
            p.loop("took", 21)
            p.lands("(defn take [(a i64) (b i64)] (-> i64) (primitive/store! (.cell took) (+ a b)) 0)",
                    "(retyped take)")
            p.lands("(live/delete take)", "(deleted take)")
            p.loop("took", 21)
            p.lands("(defn take [(b i64)] (-> i64) (primitive/store! (.cell took) (+ b 40)) 0)", "(defined take)")
            p.loop("took", 41)

        dif = "(dif [(v (ptr Q))] (-> i64) (- (.x v) (.y v)))"
        with Program("a method deleted and put back") as p:
            p.loop("summed", 3)
            p.lands(f"(impl Q {dif})", "(deleted sum)")
            p.turning(True)
            p.loop("summed", 3)
            p.lands(f"(impl Q (sum [(v (ptr Q))] (-> i64) (+ 100 (.x v) (.y v))) {dif})", "(defined sum)")
            p.loop("summed", 103)
            p.lands(f"(impl Q (sum [(w (ptr Q))] (-> i64) (+ 200 (.x w) (.y w))) {dif})", "(retyped sum)")
            p.loop("summed", 203)
            p.lands(f"(impl Q (sum [(v (ptr Q)) (k i64)] (-> i64) (+ k (.x v) (.y v))) {dif})", "(retyped sum)")
            p.loop("summed", 203)
            p.lands(f"(impl Q (sum [(v (ptr Q))] (-> i64) (+ 300 (.x v) (.y v))) {dif})", "(retyped sum)")
            p.loop("summed", 303)

        with Program("a function of another module") as p:
            p.loop("gone-far", 1001)
            p.lands("(live/delete far)", "(deleted far)", ns="help")
            p.turning(True)
            p.lands("(defn far [(a i64)] (-> i64) (+ a 2000))", "(defined far)", ns="help")
            p.loop("gone-far", 2001)

        with Program("a generic") as p:
            p.loop("picked", 5)
            p.lands("(live/delete pick)", "(deleted pick)")
            p.turning(True)
            p.lands("(defn pick [T] [(a T) (b T)] (-> T) b)", "(defined pick)")
            p.loop("picked", 6)

        with Program("one a function value was made of") as p:
            p.value("(do (primitive/store! (.cell fn-held) (primitive/fnptr-of held)) 0)")
            call = "(primitive/call-ptr (primitive/load (.cell fn-held)) 7)"
            p.check("the value calls it", p.value(call) == "107", p.value(call))
            p.lands("(live/delete held)", "(deleted held)")
            p.check("and does once it is deleted", p.value(call) == "107", p.value(call))
            p.lands("(defn held [(a i64)] (-> i64) (+ a 200))", "(defined held)")
            p.check("and calls the one put back", p.value(call) == "207", p.value(call))

        # what the function reads is laid out anew, before, with and after the
        # edit its name is taken by
        other = "(defn say [(q i64)] (-> i64) q)"
        for what, edits in (("deleted, then what it reads laid out anew", ["(live/delete say)", LAID_OUT]),
                            ("deleted as what it reads is laid out anew", ["(live/delete say)\n" + LAID_OUT]),
                            ("what it reads laid out anew as it is deleted", [LAID_OUT + "\n(live/delete say)"]),
                            ("given other types, then what it reads laid out anew", [other, LAID_OUT]),
                            ("given other types as what it reads is laid out anew", [LAID_OUT + "\n" + other])):
            with Program(what) as p:
                p.loop("seen", 2)
                for edit in edits:
                    p.lands(edit, "(")
                p.value("(do (set! (.y (.cell p)) 5) 0)")
                p.loop("seen", 5)
                p.lands("(defn say [] (-> i64) (primitive/store! (.cell seen) (+ 1000 (.y (.cell p)))) 0)", "say)")
                p.loop("seen", 1005)

        with Program("deleted, and no longer checks") as p:
            p.lands("(live/delete say)", "(deleted say)")
            said = p.lands(WITHOUT_Y, '(paused say "')
            p.check("and who still calls it", "`main` still calls it as it was (`say as [] (-> i64)`)" in said, said)
            p.turning(False)
            p.lands("(defn say [(a i64)] (-> i64) a)", "(defined say)")
            p.turning(False)
            p.lands("(defn say [] (-> i64) (primitive/store! (.cell seen) (+ 500 (.x (.cell p)))) 0)", "(retyped say)")
            p.turning(True)
            p.loop("seen", 501)

        with Program("a type the loop's defn* uses itself") as p:
            said = p.value("(defstruct Q [(z i64 :default 77) (x i64) (y i64)])")
            p.check("is not laid out anew", "`main` is a defn*" in said and "it uses `app.Q`" in said, said)
            p.turning(True)

        with Program("a chain deleted, and what it calls put back") as p:
            p.lands("(defn low [] (-> i64) 1)", "(defined low)")
            p.lands("(defn say [] (-> i64) (primitive/store! (.cell seen) (low)) 0)", "(redefined say)")
            p.loop("seen", 1)
            p.lands("(live/delete low)\n(live/delete say)", "(deleted say)")
            p.turning(True)
            p.lands("(defn low [] (-> i64) 2)", "(defined low)")
            p.loop("seen", 2)

        with Program("one nothing calls, deleted, that no longer checks") as p:
            p.lands("(defn say [] (-> i64) (primitive/store! (.cell seen) 4) 0)", "(redefined say)")
            p.lands("(defn unused [] (-> i64) (.y (.cell p)))", "(defined unused)")
            p.lands("(live/delete unused)", "(deleted unused)")
            said = p.lands(WITHOUT_Y, "(changed P)")
            p.check("is not said to be paused", "paused" not in said, said)
            p.turning(True)

    print(f"versions: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
