#!/usr/bin/env python3
"""Write the game while it runs, by editing its files.

    game/play_files.py [--keep] [--upto N] [STEP.scn…]   (compiler from $COIL, else `coil`)

`game/play.py` writes the game by sending each step's forms over nREPL, so
at the end the game is in the running program and in `game/steps`, and
`game/src` is still an empty window. This plays the same steps the way an
agent works on a live program: it edits the game's files and asks the running
game to sync them (nREPL `sync`). A step's definition replaces the form of
that name in its module's file, or is added to it (a new module is a new
file); an import replaces the import of the same module; `(live/delete NAME)`
takes the form out; and a migration (`live/init`, `live/becomes`,
`live/migrate`, `live/eager`) is written to `.live/migrations/`, beside the
running game, as an agent writes one. The steps' `expect`, `do`, `reports`
and `wait` are checked as `play.py` checks them; `reject` is a save the game
does not take, and the reason it gives contains TEXT.

The game is played in a copy of `game/` in a temporary directory. At the end
its files are the game: they are built afresh, and the new build has to start
and serve.

Exit 0 when every step held and the files build into a game that runs.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tests" / "running"))
import nrepl  # noqa: E402
from play import steps_of  # noqa: E402

COIL = os.environ.get("COIL") or shutil.which("coil")

MIGRATING = ("live/init", "live/becomes", "live/migrate", "live/eager")


def forms_of(text: str) -> list[tuple[int, int]]:
    """The top-level forms of TEXT, Coil source, as (start, end) byte spans."""
    spans, depth, start, i = [], 0, None, 0
    while i < len(text):
        c = text[i]
        if c == ";":
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        if c == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "#" and text[i + 1:i + 2] == "\\":
            i += 2  # a character literal: the character after `#\` is never a delimiter
        elif c in "([":
            if depth == 0:
                start = i
            depth += 1
        elif c in ")]":
            depth -= 1
            if depth == 0:
                spans.append((start, i + 1))
        i += 1
    return spans


def head_and_name(form: str) -> tuple[str, str]:
    """What FORM is, as a person editing its file sees it: its head and the
    name it defines (an import's module, an impl's header)."""
    tokens = re.findall(r'"(?:[^"\\]|\\.)*"|[^\s()\[\]]+|[()\[\]]', form)
    head = tokens[1] if len(tokens) > 1 else ""
    if head == "import":
        return head, tokens[2].strip('"')
    if head == "impl":
        depth, header = 0, []
        for t in tokens[2:]:
            if depth == 0 and t == "(" and header:
                # the first method: `(name [` starts it
                break
            header.append(t)
            depth += 1 if t in "([" else -1 if t in ")]" else 0
        return head, " ".join(header)
    return head, tokens[2] if len(tokens) > 2 else ""


def merged_import(was: str, new: str) -> str:
    """One import of a module that does what WAS and NEW, two imports of it,
    do together: a running program's imports only add up, so the file's one
    import has the alias either gives and every name either uses."""
    def parts(form):
        alias = re.search(r":as\s+([^\s()\[\]]+)", form)
        uses = re.search(r":use\s*(\*|\[([^\]]*)\])", form)
        names = None if not uses else ("*" if uses.group(1) == "*" else uses.group(2).split())
        return (alias.group(1) if alias else None), names
    module = re.search(r'"[^"]*"', was).group(0)
    old_alias, old_names = parts(was)
    new_alias, new_names = parts(new)
    alias = new_alias or old_alias
    if old_names == "*" or new_names == "*":
        names = "*"
    elif old_names is None and new_names is None:
        names = None
    else:
        names = list(old_names or [])
        names += [n for n in (new_names or []) if n not in names]
    out = "(import " + module
    if alias:
        out += " :as " + alias
    if names == "*":
        out += " :use *"
    elif names:
        out += " :use [" + " ".join(names) + "]"
    return out + ")"


def kind(head: str) -> str:
    if head.startswith("def") or head in ("const", "extern"):
        return "definition"
    return head


def groups_of(source: str) -> list[tuple[str, list[str]]]:
    """A step's source as its modules, each with its forms in order."""
    out = []
    for start, end in forms_of(source):
        form = source[start:end]
        head, name = head_and_name(form)
        if head == "module":
            out.append((name, []))
        else:
            out[-1][1].append(form)
    return out


def file_of(src: Path, module: str) -> Path:
    return src / (module.replace(".", "/") + ".coil")


def apply_step(src: Path, migrations: Path, source: str, counter: list[int]) -> None:
    """Edit the files as SOURCE, a step, says."""
    for module, forms in groups_of(source):
        path = file_of(src, module)
        text = path.read_text() if path.exists() else f"(module {module})\n"
        migrating = []
        for form in forms:
            head, name = head_and_name(form)
            if head in MIGRATING:
                migrating.append(form)
                continue
            spans = forms_of(text)
            if head == "live/delete":
                for start, end in reversed(spans):
                    if kind(head_and_name(text[start:end])[0]) == "definition" and \
                            head_and_name(text[start:end])[1] == name:
                        text = text[:start].rstrip("\n") + "\n" + text[end:].lstrip("\n")
                continue
            replaced = False
            for start, end in spans:
                h, n = head_and_name(text[start:end])
                if (kind(h), n) == (kind(head), name) and h != "module":
                    if head == "import":
                        # a module's imports in the running program only
                        # grow: an import of a module it imports already
                        # adds the names it uses, as a person adds them to
                        # the file's import
                        form = merged_import(text[start:end], form)
                    text = text[:start] + form + text[end:]
                    replaced = True
                    break
            if not replaced:
                text = text.rstrip("\n") + "\n\n" + form + "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if migrating:
            counter[0] += 1
            migrations.mkdir(parents=True, exist_ok=True)
            (migrations / f"{counter[0]:03d}-{module}.coil").write_text(
                f"(module {module})\n" + "\n".join(migrating) + "\n")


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

    work = Path(tempfile.mkdtemp(prefix="game-files-"))
    shutil.copytree(HERE / "src", work / "src")
    manifest = (HERE / "Coil.toml").read_text()
    manifest = manifest.replace('{ path = ".." }', f'{{ path = "{ROOT}" }}')
    manifest = manifest.replace('{ path = "../../veneer" }', f'{{ path = "{(ROOT.parent / "veneer").resolve()}" }}')
    (work / "Coil.toml").write_text(manifest)
    build = work / "build"
    build.mkdir()
    made = subprocess.run([COIL, "build", "-o", str(build / "game"), "--emit-state",
                           str(build / "game.state"), "--quiet"],
                          cwd=work, capture_output=True, text=True, timeout=600)
    if made.returncode != 0:
        print("the game did not build\n" + (made.stdout + made.stderr)[-4000:])
        return 1
    log = open(build / "game.log", "w")
    process = subprocess.Popen([str(build / "game")], cwd=build, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=log, text=True)
    failed = 0
    counter = [0]

    def fail(path, line, what, detail=""):
        nonlocal failed
        failed += 1
        print(f"FAIL {path.name} line {line}: {what}" + (f"\n     {detail}" if detail else ""), flush=True)

    try:
        port = process.stdout.readline().strip()
        if not port.isdigit():
            print("the game did not serve nREPL: " + port)
            return 1
        client = nrepl.Client(int(port), timeout=300.0)
        for path in files:
            last = ""
            for line, directive, lines in steps_of(path):
                step, _, rest = directive.partition(" ")
                source = "\n".join(lines)
                if step in ("edit", "reject"):
                    apply_step(work / "src", build / ".live" / "migrations", source, counter)
                    began = time.monotonic()
                    last = client.request(op="sync").get("value", "")
                    took = (time.monotonic() - began) * 1000
                    print(f"{took:7.0f} ms  {path.name}:{line}  {step}  {last[:160]!r}", flush=True)
                    waiting = "(pending" in last or "(rejected" in last
                    if step == "edit" and waiting:
                        fail(path, line, "the save was not taken", last)
                    if step == "reject":
                        if not waiting:
                            fail(path, line, "the save was taken", last)
                        elif rest not in last:
                            fail(path, line, f"the reason does not contain {rest!r}", last)
                elif step == "reports":
                    if rest not in last:
                        fail(path, line, f"the sync said {last!r}", f"wanted {rest!r}")
                elif step in ("do", "expect"):
                    expression, _, wanted = rest.rpartition(" = ") if step == "expect" else (rest, "", "")
                    reply = client.eval(expression, ns="game.play")
                    if "eval-error" in reply.get("status", []):
                        fail(path, line, expression, reply.get("err", ""))
                    elif step == "expect" and reply.get("value") != wanted.strip():
                        fail(path, line, expression, f"got {reply.get('value')!r}, wanted {wanted.strip()!r}")
                elif step == "wait":
                    time.sleep(float(rest) if rest else 0.3)
                elif step == "shot":
                    pass
                else:
                    fail(path, line, f"unknown step {directive!r}")
                if process.poll() is not None:
                    fail(path, line, f"the game stopped (exit {process.returncode})")
                    return 1
        final = client.request(op="sync").get("value", "")
        if final != "()":
            fail(Path("end"), 0, "the running game does not have what its files say", final)
        client.close()
    finally:
        if keep and failed == 0 and process.poll() is None:
            print(f"the game is running: pid {process.pid}, in {work}")
        else:
            process.kill()
            process.wait()
        log.close()

    # the files are the game: they build, and what they build runs
    fresh = subprocess.run([COIL, "build", "-o", str(work / "fresh"), "--quiet"],
                           cwd=work, capture_output=True, text=True, timeout=600)
    if fresh.returncode != 0:
        fail(Path("end"), 0, "the game's files do not build", (fresh.stdout + fresh.stderr)[-3000:])
    else:
        again = subprocess.Popen([str(work / "fresh")], cwd=build, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        served = again.stdout.readline().strip()
        time.sleep(1.0)
        alive = again.poll() is None
        again.kill()
        again.wait()
        if not alive:
            fail(Path("end"), 0, "the game built from its files stopped")
        print(f"the game's files build, and the game they build runs (it says {served!r})")
    print(f"the files: {work / 'src'}")
    print("0 failed" if failed == 0 else f"{failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
