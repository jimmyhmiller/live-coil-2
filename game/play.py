#!/usr/bin/env python3
"""Write the game while it runs.

    game/play.py [--keep] [--upto N] [STEP.scn…]     (compiler from $COIL, else `coil`)

Builds the empty game (`game/src`), starts it, and sends every step of
`game/steps` in order over nREPL, as a person at an editor would. A step file
holds edits and what must be true after them:

    ;;@ edit               the source that follows is sent as one edit, which
                           the game accepts; its first form names its module
    ;;@ reject TEXT        the edit is refused, and the reason contains TEXT
    ;;@ reports TEXT       the last edit's reply contains TEXT
    ;;@ do EXPR            EXPR is evaluated in game.play
    ;;@ expect EXPR = N    EXPR, in game.play, prints N
    ;;@ wait [SECONDS]     let the game run
    ;;@ shot NAME          keep a picture of the window as build/shots/NAME.png

Every edit's time is printed. With --keep the game is left running at the end
(its port in build/.nrepl-port); otherwise it is stopped. The window is opened
without taking the keyboard when $GAME_NOFOCUS names a library to insert.

Exit 0 when every step held.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tests" / "running"))
import nrepl  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")
BUILD = HERE / "build"
SNAPSHOT = BUILD / "window.png"


def steps_of(path: Path):
    """The steps of PATH: (line, directive, source lines)."""
    steps, current = [], None
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if line.startswith(";;@ "):
            current = (number, line[4:].strip(), [])
            steps.append(current)
        elif current is not None:
            current[2].append(line)
    return steps


def module_and_body(source: str) -> tuple[str, str]:
    text = source.lstrip()
    while text.startswith(";"):
        text = text.split("\n", 1)[1].lstrip()
    assert text.startswith("(module "), source
    end = text.index(")")
    return text[len("(module "):end].strip(), text[end + 1:].strip()


def refused(reply: dict) -> bool:
    return "eval-error" in reply.get("status", [])


def main() -> int:
    arguments = sys.argv[1:]
    keep = "--keep" in arguments
    arguments = [a for a in arguments if a != "--keep"]
    upto = None
    if arguments[:1] == ["--upto"]:
        upto, arguments = int(arguments[1]), arguments[2:]
    files = [Path(a) for a in arguments] or sorted((HERE / "steps").glob("*.scn"))
    if upto is not None:
        files = files[:upto]
    BUILD.mkdir(exist_ok=True)
    (BUILD / "shots").mkdir(exist_ok=True)
    build = subprocess.run([COIL, "build", "-o", str(BUILD / "game"),
                            "--emit-state", str(BUILD / "game.state"), "--quiet"],
                           cwd=HERE, capture_output=True, text=True, timeout=600)
    if build.returncode != 0:
        print("the game did not build\n" + (build.stdout + build.stderr)[-4000:])
        return 1
    env = dict(os.environ, VENEER_SNAPSHOT=str(SNAPSHOT))
    command = [str(BUILD / "game")]
    if os.environ.get("GAME_NOFOCUS"):
        # `env` so the library is inserted into the game and nothing before it
        command = ["/usr/bin/env", f"DYLD_INSERT_LIBRARIES={os.environ['GAME_NOFOCUS']}"] + command
    if os.environ.get("GAME_DEBUGGER"):
        command = os.environ["GAME_DEBUGGER"].split() + command
    log = open(BUILD / "game.log", "w")
    process = subprocess.Popen(command, cwd=BUILD, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=log, text=True)
    failed = 0
    times = []

    def fail(path, line, what, detail=""):
        nonlocal failed
        failed += 1
        print(f"FAIL {path.name} line {line}: {what}" + (f"\n     {detail}" if detail else ""),
              flush=True)

    try:
        port = process.stdout.readline().strip()
        # under a debugger ($GAME_DEBUGGER, a command the game's is appended
        # to), what the debugger says comes first
        while os.environ.get("GAME_DEBUGGER") and port and not port.isdigit():
            port = process.stdout.readline().strip()
        if not port.isdigit():
            print("the game did not serve nREPL: " + port)
            return 1
        (BUILD / ".nrepl-port").write_text(port)
        if os.environ.get("GAME_DEBUGGER"):
            import threading
            threading.Thread(target=lambda: [log.write(line) or log.flush() for line in process.stdout],
                             daemon=True).start()
        client = nrepl.Client(int(port), timeout=120.0)
        for path in files:
            last = None
            for line, directive, lines in steps_of(path):
                kind, _, rest = directive.partition(" ")
                source = "\n".join(lines)
                try:
                    if kind in ("edit", "reject"):
                        module, body = module_and_body(source)
                        began = time.monotonic()
                        reply = client.eval(body, ns=module)
                        took = (time.monotonic() - began) * 1000
                        last = reply
                        times.append((took, path.name, line))
                        print(f"{took:7.0f} ms  {path.name}:{line}  {kind}  "
                              f"{reply.get('value', reply.get('err', '')).strip()[:int(os.environ.get("PLAY_WIDTH", "200"))]!r}", flush=True)
                        if kind == "edit" and refused(reply):
                            fail(path, line, "the edit was refused", reply.get("err", ""))
                        if kind == "reject":
                            if not refused(reply):
                                fail(path, line, "the edit was accepted", reply.get("value", ""))
                            elif rest not in reply.get("err", ""):
                                fail(path, line, f"the reason does not contain {rest!r}", reply.get("err", ""))
                    elif kind == "reports":
                        got = (last or {}).get("value", "")
                        if rest not in got:
                            fail(path, line, f"the report is {got!r}", f"wanted {rest!r}")
                    elif kind == "do":
                        reply = client.eval(rest, ns="game.play")
                        if refused(reply):
                            fail(path, line, rest, reply.get("err", ""))
                    elif kind == "expect":
                        expression, _, wanted = rest.rpartition(" = ")
                        reply = client.eval(expression, ns="game.play")
                        if refused(reply):
                            fail(path, line, expression, reply.get("err", ""))
                        elif reply.get("value") != wanted.strip():
                            fail(path, line, expression,
                                 f"got {reply.get('value')!r}, wanted {wanted.strip()!r}")
                    elif kind == "wait":
                        time.sleep(float(rest) if rest else 0.3)
                    elif kind == "shot":
                        # the window is pictured once a second
                        SNAPSHOT.unlink(missing_ok=True)
                        deadline = time.monotonic() + 5
                        while not SNAPSHOT.exists() and time.monotonic() < deadline:
                            time.sleep(0.1)
                        time.sleep(0.2)
                        if SNAPSHOT.exists():
                            shutil.copy(SNAPSHOT, BUILD / "shots" / f"{rest}.png")
                        else:
                            fail(path, line, "no picture of the window was written")
                    else:
                        fail(path, line, f"unknown step {directive!r}")
                except (OSError, ConnectionError) as error:
                    fail(path, line, f"no reply to {directive!r}: {error}",
                         f"game exit {process.poll()}")
                    raise
                if process.poll() is not None:
                    fail(path, line, f"the game stopped (exit {process.returncode})")
                    return 1
        client.close()
    except (OSError, ConnectionError):
        pass
    finally:
        if keep and failed == 0 and process.poll() is None:
            print(f"the game is running: pid {process.pid}, nREPL port in {BUILD / '.nrepl-port'}")
        else:
            process.kill()
            process.wait()
        log.close()
    if times:
        ordered = sorted(t for t, _, _ in times)
        slowest = max(times)
        print(f"{len(times)} edits: median {ordered[len(ordered) // 2]:.0f} ms, "
              f"slowest {slowest[0]:.0f} ms ({slowest[1]}:{slowest[2]})")
    print("0 failed" if failed == 0 else f"{failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
