#!/usr/bin/env python3
"""A live program builds as any program does.

    tests/running/builds.py                (compiler from $COIL, else `coil`)

- Built without its compiler state (`coil build` with no `--emit-state`), a
  live program compiles and runs: every `eval` is refused as
  `state-unavailable`, saying where the state was looked for, and the program
  keeps running.
- A project whose `Coil.toml` registers a checker of its own
  (`[metaprograms] use`) builds with its state, its checker still judges it,
  and it is edited as any live program is. The checker is code the compiler
  runs, not a module of the program, and is not made live.

Exit 0 when every check holds.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import nrepl  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")

APP = '(module app) (import "live")\n(defn answer [] (-> i64) 42)\n'

# A checker that reports every function named `forbidden`. Its helpers are
# ordinary functions, of no `Code`, written with `cond` and a `let` with a
# `mut` binding, as game-attempt-1's `tools/boundaries.coil` is; made live,
# such a module does not compile.
CHECKER = """(module tools.check)
(import "coil.meta" :as meta)
(import "coil.primitive" :as primitive)

(defn forbidden? [(name (slice u8))] (-> bool)
  (let [(mut seen) false]
    (cond (= name "forbidden") (set! seen true)
          :else 0)
    (load seen)))

(defn kind [(form Code)] (-> i64)
  (cond (not (primitive/code-list? form)) 0
        (< (primitive/code-count form) 2) 0
        (forbidden? (primitive/code-source (primitive/code-nth form 1))) 2
        :else 1))

(defn check [(modules Code)] (-> void)
  (let [(mut found) 0]
    (for [i (range 0 (primitive/code-count modules))]
      (let [m (primitive/code-nth modules i)]
        (for [j (range 1 (primitive/code-count m))]
          (when (= (kind (primitive/code-nth m j)) 2)
            (primitive/report (primitive/code-nth m j) "forbidden is forbidden")
            (set! found (+ (load found) 1))
            0))))
    (do)))

(meta/register-checker check)
"""


def start(executable: Path, cwd: Path, state: str | None = None):
    environment = dict(os.environ)
    if state is not None:
        environment["LIVE_STATE"] = state
    process = subprocess.Popen([str(executable)], cwd=cwd, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, text=True, env=environment)
    return process, nrepl.Client(int(process.stdout.readline()))


def stop(process, client):
    client.close()
    process.stdin.close()
    process.wait(timeout=10)


def without_state(failures: list[str]) -> None:
    with tempfile.TemporaryDirectory(prefix="live-builds-") as raw:
        work = Path(raw)
        (work / "app.coil").write_text(APP)
        shutil.copy(HERE / "serve.coil", work / "serve.coil")
        environment = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        build = subprocess.run([COIL, "build", str(work / "serve.coil"), "-o", str(work / "plain"),
                                "--quiet"],
                               cwd=work, env=environment, capture_output=True, text=True,
                               timeout=600)
        if build.returncode != 0:
            failures.append("FAIL a live program built without its state did not build:\n"
                            + (build.stdout + build.stderr)[-2000:])
            return
        process, client = start(work / "plain", work)
        try:
            for code in ("(answer)", "(defn answer [] (-> i64) 7)"):
                reply = client.eval(code, ns="app")
                if reply.get("ex") != "state-unavailable" or "plain.state" not in reply.get("err", ""):
                    failures.append(f"FAIL built without its state, {code} was answered {reply}")
        finally:
            stop(process, client)
        if process.returncode != 0:
            failures.append(f"FAIL built without its state, the program exited {process.returncode}")


def with_a_checker(failures: list[str]) -> None:
    with tempfile.TemporaryDirectory(prefix="live-builds-") as raw:
        work = Path(raw)
        (work / "src").mkdir()
        (work / "tools").mkdir()
        (work / "src" / "app.coil").write_text(APP)
        shutil.copy(HERE / "serve.coil", work / "src" / "serve.coil")
        (work / "tools" / "check.coil").write_text(CHECKER)
        manifest = (
            '[package]\nname = "checked"\nentry = "src/serve.coil"\n'
            'source-roots = ["src", "tools"]\n\n'
            f'[dependencies]\nlive = {{ path = "{ROOT}" }}\n\n'
            '[metaprograms]\nuse = ["tools.check"]\n')
        (work / "Coil.toml").write_text(manifest)
        build = subprocess.run([COIL, "build", "-o", str(work / "checked"),
                                "--emit-state", str(work / "checked.state"), "--quiet"],
                               cwd=work, capture_output=True, text=True, timeout=600)
        if build.returncode != 0:
            failures.append("FAIL a project with a checker of its own did not build with its state:\n"
                            + (build.stdout + build.stderr)[-2000:])
            return
        process, client = start(work / "checked", work)
        try:
            before = client.eval("(answer)", ns="app")
            edit = client.eval("(defn answer [] (-> i64) 7)", ns="app")
            after = client.eval("(answer)", ns="app")
        finally:
            stop(process, client)
        if before.get("value") != "42" or after.get("value") != "7" or "eval-error" in edit.get("status", []):
            failures.append(f"FAIL a project with a checker of its own was not edited: "
                            f"{before} {edit} {after}")
        # the checker still judges the program
        (work / "src" / "app.coil").write_text(APP + "(defn forbidden [] (-> i64) 0)\n")
        judged = subprocess.run([COIL, "build", "-o", str(work / "judged"),
                                 "--emit-state", str(work / "judged.state"), "--quiet"],
                                cwd=work, capture_output=True, text=True, timeout=600)
        if judged.returncode == 0 or "forbidden is forbidden" not in judged.stdout + judged.stderr:
            failures.append("FAIL a project's own checker did not judge its live build:\n"
                            + (judged.stdout + judged.stderr)[-2000:])


def main() -> int:
    failures: list[str] = []
    without_state(failures)
    with_a_checker(failures)
    for failure in failures:
        print(failure)
    print(f"builds: 2 programs, {len(failures)} failures")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
