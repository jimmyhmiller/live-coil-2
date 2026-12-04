#!/usr/bin/env python3
"""Run scenario files against running programs (RULES.md 9, SPEC.md A3).

    tests/running/run.py [-j N] FILE.scn…        (compiler from $COIL, else `coil`)

The files are the ones tests/scenarios.coil runs in a session. Here each
scenario is a program: its first edit is built ahead of time with
`coil build --emit-state`, the program is started, and every later step
reaches it over nREPL while it runs.

    ;;@ scenario NAME      a new program
    ;;@ module NAME        the source of another module of the program
    ;;@ edit               the first is the program's source; a later one is
                           sent as an edit, which the program accepts
    ;;@ reject TEXT        the edit is refused, and the reason contains TEXT
    ;;@ unsupported TEXT   the edit is one live does not support yet: refused
                           as `not-implemented`, and the reason contains TEXT
    ;;@ report TEXT        the last edit's reply is exactly TEXT
    ;;@ reports TEXT       the last edit's reply contains TEXT
    ;;@ expect EXPR = N    EXPR, in module app, prints N
    ;;@ fails EXPR ~ TEXT  EXPR does not compile; the reason contains TEXT
    ;;@ wait               let the program's threads run for a moment
    ;;@ waited TEXT        the last edit had to wait for the program's threads,
                           and what it said meanwhile contains TEXT
    ;;@ prompt             the last edit landed without saying it had to wait
    ;;@ meanwhile EXPR = N the next edit has to wait, and while it does EXPR,
                           sent by another client, prints N: it is answered
                           before the edit is
    ;;@ stderr TEXT        what the program has written to standard error
                           contains TEXT
    ;;@ ahead              the source that follows is an edit another client
                           sends while the next edit waits: it is accepted
                           (what the next edit waits for, it is the edit
                           that lets it land; its reply may come after)

The build of a program replies nothing, so a report step that follows a
scenario's first edit has nothing to check and is passed over.

`LIVE_TEST_JOBS=N` runs N programs at a time when there is no `-j N` (4 by default).
`LIVE_NAP_TIMES=N` makes the long naps of the scenarios' programs, `(nap MS)` of a
second or more, N times as long: an edit that is to land while a thread naps has that
long, which a compiler that checks itself as it goes may need. Without it, they are as
they are written.

Exit 0 when every step of every scenario held.
"""
from __future__ import annotations

import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import nrepl  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")


NAP_TIMES = int(os.environ.get("LIVE_NAP_TIMES", "1"))


def with_naps(text: str) -> str:
    """TEXT, a scenario file's, with its long naps NAP_TIMES as long."""
    if NAP_TIMES == 1:
        return text
    return re.sub(r"\(nap (\d{4,})\)", lambda m: f"(nap {int(m.group(1)) * NAP_TIMES})", text)


def scenarios(path: Path):
    """Each scenario of PATH: its name and its steps (line, directive, source)."""
    name, steps, current = None, [], None
    for number, line in enumerate(with_naps(path.read_text()).splitlines(), 1):
        if line.startswith(";;@ "):
            directive = line[4:].strip()
            if directive.startswith("scenario"):
                if name is not None:
                    yield name, steps
                name, steps, current = directive[8:].strip(), [], None
            else:
                current = [number, directive, []]
                steps.append(current)
        elif current is not None:
            current[2].append(line)
    if name is not None:
        yield name, steps


def module_and_body(source: str) -> tuple[str, str]:
    """The module SOURCE starts by naming, and the rest: a request names its module itself."""
    text = source.lstrip()
    assert text.startswith("(module "), source
    end = text.index(")")
    return text[len("(module "):end].strip(), text[end + 1:].strip()


# how long a step may take, as tests/scenarios.coil allows one: an edit that
# waits says so meanwhile, and is not answered until it lands
STEP_SECONDS = 300


def send_edit(client, source: str) -> dict:
    module, body = module_and_body(source)
    return client.eval(body, seconds=STEP_SECONDS, ns=module)


def run_scenario(path: Path, name: str, steps) -> list[str]:
    failures: list[str] = []

    def fail(line, what, detail=""):
        failures.append(f"FAIL {path} [{name}] line {line}: {what}"
                        + (f"\n     {detail}" if detail else ""))

    first = next((i for i, s in enumerate(steps) if s[1] == "edit"), None)
    before_edit = [s for s in steps[:first] if s[1].split()[0] in ("reject", "unsupported", "expect", "fails")] \
        if first is not None else steps
    program = '(module app) (import "live")\n' if (first is None or before_edit) \
        else "\n".join(steps[first][2]) + "\n"
    built_from = None if (first is None or before_edit) else first

    with tempfile.TemporaryDirectory(prefix="live-running-") as raw:
        work = Path(raw)
        (work / "app.coil").write_text(program)
        # a scenario's other modules, each a file of its own
        for _, directive, lines in steps:
            if directive.startswith("module "):
                (work / f"{directive[7:].strip()}.coil").write_text("\n".join(lines) + "\n")
        shutil.copy(HERE / "serve.coil", work / "serve.coil")
        env = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work}")
        build = subprocess.run([COIL, "build", str(work / "serve.coil"), "-o", str(work / "program"),
                                "--emit-state", str(work / "program.state"), "--quiet"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=600)
        if build.returncode != 0:
            line = steps[built_from][0] if built_from is not None else 0
            fail(line, "the program did not build", (build.stdout + build.stderr)[-2000:])
            return failures
        process = subprocess.Popen([str(work / "program")], cwd=work, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        said: list[str] = []
        reader = threading.Thread(target=lambda: said.extend(iter(process.stderr.readline, "")),
                                  daemon=True)
        reader.start()
        try:
            port_line = process.stdout.readline().strip()
            if not port_line.isdigit():
                process.wait(timeout=5)
                reader.join(timeout=5)
                fail(0, "the program did not serve nREPL", port_line + "".join(said)[-2000:])
                return failures
            client = nrepl.Client(int(port_line))
            last_reply = None  # of the last edit sent; None for the build
            meanwhile = None   # (line, expression, wanted) for the next edit
            ahead = None       # (line, source) another client sends meanwhile
            for index, (line, directive, lines) in enumerate(steps):
                kind, _, rest = directive.partition(" ")
                source = "\n".join(lines)
                try:
                    if kind == "module":
                        continue
                    if kind == "edit":
                        if index == built_from:
                            last_reply = None
                            continue
                        beside = None
                        if meanwhile is not None:
                            beside = {}

                            def ask(asked=meanwhile, got=beside):
                                time.sleep(0.6)
                                other = nrepl.Client(int(port_line))
                                got["reply"] = other.eval(asked[1], ns="app")
                                got["at"] = time.monotonic()
                                other.close()
                            asker = threading.Thread(target=ask, daemon=True)
                            asker.start()
                        before = None
                        if ahead is not None:
                            before = {}

                            def send_ahead(sent=ahead, got=before):
                                time.sleep(1.5)
                                other = nrepl.Client(int(port_line))
                                got["reply"] = send_edit(other, sent[1])
                                got["at"] = time.monotonic()
                                other.close()
                            sender = threading.Thread(target=send_ahead, daemon=True)
                            sender.start()
                        reply = send_edit(client, source)
                        landed = time.monotonic()
                        last_reply = reply
                        if before is not None:
                            sender.join(timeout=60)
                            at, _ = ahead
                            ahead = None
                            answer = before.get("reply")
                            if answer is None:
                                fail(at, "the edit sent ahead was not answered")
                            elif "eval-error" in answer.get("status", []):
                                fail(at, "the edit sent ahead was refused", answer.get("err", ""))
                        if "eval-error" in reply.get("status", []):
                            fail(line, "the edit was refused", reply.get("err", ""))
                        if beside is not None:
                            asker.join(timeout=30)
                            at, expression, wanted = meanwhile
                            meanwhile = None
                            answer = beside.get("reply")
                            if answer is None:
                                fail(at, f"{expression} was not answered")
                            elif answer.get("value") != wanted:
                                fail(at, expression, f"got {answer.get('value')!r}, wanted {wanted!r}")
                            elif beside["at"] > landed:
                                fail(at, f"{expression} was answered after the edit landed")
                    elif kind == "reject":
                        reply = send_edit(client, source)
                        if "eval-error" not in reply.get("status", []):
                            fail(line, "the edit was accepted", reply.get("value", ""))
                        elif rest not in reply.get("err", ""):
                            fail(line, f"the reason does not contain {rest!r}", reply.get("err", ""))
                    elif kind == "unsupported":
                        reply = send_edit(client, source)
                        if "eval-error" not in reply.get("status", []):
                            fail(line, "the edit was accepted", reply.get("value", ""))
                        elif reply.get("ex") != "not-implemented":
                            fail(line, f"the edit was refused as {reply.get('ex')!r}, not as not-implemented",
                                 reply.get("err", ""))
                        elif rest not in reply.get("err", ""):
                            fail(line, f"the reason does not contain {rest!r}", reply.get("err", ""))
                    elif kind in ("report", "reports"):
                        if last_reply is None:
                            continue
                        got = last_reply.get("value", "")
                        if (kind == "report" and got != rest) or (kind == "reports" and rest not in got):
                            fail(line, f"the report is {got!r}", f"wanted {rest!r}")
                    elif kind == "expect":
                        expression, _, wanted = rest.rpartition(" = ")
                        reply = client.eval(expression, seconds=STEP_SECONDS, ns="app")
                        if "eval-error" in reply.get("status", []):
                            fail(line, expression, reply.get("err", ""))
                        elif reply.get("value") != wanted.strip():
                            fail(line, expression, f"got {reply.get('value')!r}, wanted {wanted.strip()!r}")
                    elif kind == "fails":
                        expression, _, wanted = rest.partition(" ~ ")
                        reply = client.eval(expression, seconds=STEP_SECONDS, ns="app")
                        if "eval-error" not in reply.get("status", []):
                            fail(line, f"{expression} compiled", reply.get("value", ""))
                        elif wanted not in reply.get("err", ""):
                            fail(line, f"the reason does not contain {wanted!r}", reply.get("err", ""))
                    elif kind == "wait":
                        time.sleep(0.2)
                    elif kind == "ahead":
                        ahead = (line, source)
                    elif kind == "meanwhile":
                        expression, _, wanted = rest.rpartition(" = ")
                        meanwhile = (line, expression, wanted.strip())
                    elif kind == "waited":
                        notes = (last_reply or {}).get("notes", "")
                        if rest not in notes:
                            fail(line, f"what the edit said while it waited is {notes!r}",
                                 f"wanted {rest!r}")
                    elif kind == "prompt":
                        notes = (last_reply or {}).get("notes", "")
                        if notes:
                            fail(line, "the edit had to wait", notes)
                    elif kind == "stderr":
                        # what the program wrote before it replied reaches the
                        # thread that reads its standard error a moment later
                        deadline = time.monotonic() + 3
                        while rest not in "".join(said) and time.monotonic() < deadline:
                            time.sleep(0.05)
                        if rest not in "".join(said):
                            fail(line, f"standard error is {''.join(said)[-600:]!r}",
                                 f"wanted {rest!r}")
                    else:
                        fail(line, f"unknown step {directive!r}")
                except (OSError, ConnectionError) as error:
                    fail(line, f"no reply to {directive!r}: {error}",
                         f"program exit {process.poll()}")
                    break
            client.close()
        finally:
            try:
                process.stdin.close()
                process.wait(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                process.kill()
                process.wait()
    return failures


def main() -> int:
    arguments = sys.argv[1:]
    jobs = int(os.environ.get("LIVE_TEST_JOBS", "4"))
    if arguments[:1] == ["-j"]:
        jobs, arguments = int(arguments[1]), arguments[2:]
    if not COIL or not arguments:
        print(__doc__)
        return 2
    work = [(Path(f), name, steps) for f in arguments for name, steps in scenarios(Path(f))]
    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for failures in pool.map(lambda w: run_scenario(*w), work):
            for failure in failures:
                print(failure, flush=True)
            failed += len(failures)
    print(f"{len(work)} running scenarios, {failed} failed steps")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
