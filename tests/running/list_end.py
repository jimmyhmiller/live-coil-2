#!/usr/bin/env python3
"""A value the program has in memory of its own right where a list's storage ends is
not taken for that list's end (research round 64): an edit that lays its type out
anew, and builds the list again, would have made the pointer to it point past the new
storage, at nothing. It is refused, as it is for such a value anywhere else, and the
value is as it was; once the program no longer points at one, the edit lands.

The program makes lists until malloc puts a value at one's end: for a struct, and for a
map whose keys are of one.

    tests/running/list_end.py         (compiler from $COIL, else `coil`)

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
(import "coil.primitive" :as primitive)
(import "coil.time" :as time)
(import "coil.arraylist" :use *)
(import "coil.alloc" :as alloc :use [malloc-allocator])
(import "coil.hashmap" :use *)
(import "coil.var" :use [Var var-static])
(defstruct P [(a i64) (b i64)])
(def many (Var :cell (primitive/alloc-static (ArrayList T))))
(def beside (Var :cell (primitive/alloc-static (ptr T))))
(defn ends [] (-> i64)
  (+ (primitive/cast i64 (.data (load (.cell many)))) (* (.cap (load (.cell many))) (primitive/cast i64 (primitive/sizeof T)))))
(defn make! [] (-> bool)
  (let [(mut found) false]
    (for [try 0 5000]
      (unless (load found)
        (primitive/store! (.cell many) (ArrayList::new [T] (malloc-allocator)))
        (push! (.cell many) VALUE)
        (push! (.cell many) VALUE)
        (let [p (alloc/box! (malloc-allocator) T VALUE)]
          (when (= (primitive/cast i64 p) (ends))
            (primitive/store! (.cell beside) p)
            (set! found true)
            0))
        0))
    (load found)))
FILL

(def there (var-static i64 0))

(defn* main [] (-> i64)
  (when (make!) (set there 1) 0)
  (live/start-nrepl! "127.0.0.1" 0)
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""

P_MORE = "(defstruct P [(z i64 :default 5) (a i64) (b i64)])"
KINDS = {
    "a struct": ("P", "(P :a 7 :b 8)", "(defn fill! [] (-> i64) 0)\n(defn got [] (-> i64) (.b (primitive/load (.cell beside))))", "8"),
    "a map keyed by one": (
        "(HashMap P i64)", "(HashMap::new-scalar [P i64] (malloc-allocator))",
        "(defn fill! [] (-> i64) (set! (primitive/load (.cell beside)) (P :a 1 :b 2) 3) 0)\n"
        "(defn got [] (-> i64) (match (get (primitive/load (.cell beside)) (P :a 1 :b 2)) (Some [v] v) (None [] -1)))", "3"),
}


def main() -> int:
    failures = []
    for what, (type_, value, fill, got) in KINDS.items():

        def check(said: str, ok: bool, seen) -> None:
            print(("ok   " if ok else "FAIL ") + what + ": " + said, flush=True)
            if not ok:
                print(f"     got {str(seen)[-900:]!r}")
                failures.append(what)

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            text = APP.replace("FILL", fill).replace("VALUE", value)
            for a, b in (("(ArrayList T)", f"(ArrayList {type_})"), ("(ptr T)", f"(ptr {type_})"), ("sizeof T", f"sizeof {type_}"),
                         ("[T]", f"[{type_}]"), ("(malloc-allocator) T ", f"(malloc-allocator) {type_} ")):
                text = text.replace(a, b)
            (work / "app.coil").write_text(text)
            env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}", LIVE_WATCH="0")
            build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                                   cwd=work, env=env, capture_output=True, text=True, timeout=900)
            if build.returncode != 0:
                check("builds", False, build.stdout + build.stderr)
                continue
            program = subprocess.Popen([str(work / "app")], cwd=work, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                port = work / ".nrepl-port"
                for _ in range(400):
                    if port.exists() and port.read_text().strip():
                        break
                    time.sleep(0.05)
                client = nrepl.Client(int(port.read_text().strip()), timeout=120)

                def value_of(code: str) -> str:
                    r = client.eval(code, ns="app")
                    return r.get("value", "") or ("ERR " + r.get("ex", "") + " " + r.get("err", ""))

                said = value_of("(get there)")
                if said != "1" and sys.platform != "darwin":
                    # an allocator that never puts one there has nothing to mistake
                    print(f"ok   {what}: this malloc puts none at a list's end ({said})")
                    continue
                check("malloc puts one at a list's end", said == "1", said)
                value_of("(fill!)")
                check("is there", value_of("(got)") == got, value_of("(got)"))
                said = value_of(P_MORE)
                check("its type laid out anew is refused", "needs-migration" in said and "app.beside" in said, said)
                check("and it is as it was", value_of("(got)") == got, value_of("(got)"))
                value_of(f"(do (primitive/store! (.cell beside) (primitive/cast (ptr {type_}) 0)) 0)")
                said = value_of(P_MORE)
                check("with no pointer to it, the edit lands", "(changed P)" in said, said)
                check("and the list has what it had", value_of("(len (load (.cell many)))") == "2", value_of("(len (load (.cell many)))"))
                client.close()
            except (OSError, EOFError) as error:
                check("the program goes on", False, (repr(error), program.poll()))
            finally:
                program.kill()
                program.wait()
    print(f"list end: {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
