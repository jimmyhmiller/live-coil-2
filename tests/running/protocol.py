#!/usr/bin/env python3
"""A live program serves the requests nREPL clients send (SPEC.md A3).

    tests/running/protocol.py              (compiler from $COIL, else `coil`)

An editor's `eval` carries more than `code` and `ns`: where the form is, with
`line` and `column` as bencode integers, and keys whose values are lists or
dictionaries (CIDER sends `nrepl.middleware.print/options`). A program serves
such a request as it serves one without them, on the same connection, and
goes on serving that connection afterwards.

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

APP = """(module app)
(import "live")
(import "live.nrepl")
(import "coil.io" :use *)
(import "coil.time" :as time)

(defn answer [] (-> i64) 1)

(defn* main [] (-> i64)
  (println "serving {}" (live/start-nrepl! "127.0.0.1" 0))
  (loop
    (match (time/Duration::millis 20)
      (Ok [d] (time/sleep d))
      (Err [_] 0)))
  0)
"""


def start(work: Path) -> tuple[subprocess.Popen, int]:
    (work / "app.coil").write_text(APP)
    env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
    build = subprocess.run([COIL, "build", "app.coil", "-o", "app", "--emit-state", "app.state"],
                           cwd=work, env=env, capture_output=True, text=True)
    if build.returncode != 0:
        raise SystemExit(f"FAIL: the program did not build\n{build.stdout}{build.stderr}")
    program = subprocess.Popen([str(work / "app")], cwd=work,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    port_file = work / ".nrepl-port"
    for _ in range(200):
        if port_file.exists() and port_file.read_text().strip():
            return program, int(port_file.read_text().strip())
        if program.poll() is not None:
            raise SystemExit(f"FAIL: the program stopped\n{program.stdout.read().decode()}")
        time.sleep(0.05)
    program.kill()
    raise SystemExit("FAIL: the program did not start serving")


def main() -> int:
    failures = []

    def check(what: str, ok: bool, seen) -> None:
        print(("ok   " if ok else "FAIL ") + what)
        if not ok:
            print(f"     got {seen!r}")
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        program, port = start(Path(tmp))
        try:
            client = nrepl.Client(port)
            reply = client.eval("(defn answer [] (-> i64) 2)", ns="app",
                                file="app.coil", line=7, column=1)
            check("an edit with file, line and column lands",
                  reply.get("value") == "((redefined answer))", reply)
            reply = client.eval("(answer)", ns="app", file="app.coil", line=30, column=3)
            check("an expression with file, line and column runs",
                  reply.get("value") == "2", reply)
            reply = client.eval("(defn answer [] (-> i64) 3)", ns="app",
                                **{"nrepl.middleware.print/options": {"right-margin": 80},
                                   "nrepl.middleware.print/keys": ["value"]})
            check("an edit with a dictionary and a list among its keys lands",
                  reply.get("value") == "((redefined answer))", reply)
            reply = client.eval("(answer)", ns="app")
            check("the connection is served afterwards", reply.get("value") == "3", reply)
            client.close()

            # Coil's diagnostic names the place in the file the code came from
            # (RULES.md 5), on whichever line of the code the mistake is.
            client = nrepl.Client(port)
            reply = client.eval("(defn answer [] (-> i64)\n  (+ 1 true))", ns="app",
                                file="src/app.coil", line=40, column=1)
            check("a rejected edit is reported at its line in the file",
                  "src/app.coil:41:8" in reply.get("err", ""), reply)
            reply = client.eval("(+ 1 true)", ns="app", file="src/app.coil", line=30, column=3)
            check("an expression that does not compile is reported at its line and column",
                  "src/app.coil:30:8" in reply.get("err", ""), reply)
            reply = client.eval("(defn answer [] (-> i64)\n  (+ 1 true))", ns="app")
            check("an edit that says no place is not reported at the last one's",
                  "eval-error" in reply.get("status", []) and "src/app.coil" not in reply.get("err", ""),
                  reply)
            reply = client.eval("(answer)", ns="app")
            check("and none of them changed the program", reply.get("value") == "3", reply)
            client.close()

            # A read from a socket can end anywhere: inside an integer, a list
            # or a dictionary. Every prefix of the request is one to wait on.
            client = nrepl.Client(port)
            request = nrepl.encode({"op": "eval", "id": "slow", "ns": "app",
                                    "code": "(defn answer [] (-> i64) -12)",
                                    "file": "app.coil", "line": 7, "column": -1,
                                    "nrepl.middleware.print/options": {"a": [1, {"b": "c"}]}})
            for i in range(len(request)):
                client.socket.sendall(request[i:i + 1])
                time.sleep(0.002)
            while True:
                reply = client.receive()
                if reply.get("id") == "slow" and "status" in reply:
                    break
            check("a request sent a byte at a time lands",
                  reply.get("value") == "((redefined answer))", reply)
            reply = client.eval("(answer)", ns="app")
            check("and the connection is served afterwards", reply.get("value") == "-12", reply)
            client.close()
        except ConnectionError as e:
            check("the program served every request", False, str(e))
        finally:
            program.kill()
            program.wait()

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
