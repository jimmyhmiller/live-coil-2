#!/usr/bin/env python3
"""Build real programs as live programs and check they behave as they did.

    tests/running/examples.py [DIRECTORY]       (compiler from $COIL, else `coil`)

DIRECTORY (by default Coil's own examples, `../coil/src/examples`, when that
checkout is there) holds single-file programs. Each one that has a `main` is
built twice: as it is, and with `(import "live")` added and `--emit-state`, so
that every function of it is live. The two must exit alike and print the same
(a line that is the program's own path is the same line).

This is how the shapes of function a real program uses reach the transform:
pattern parameters, constant type parameters, calling conventions of their own.
Exit 0 when every program behaves the same, or when there is no DIRECTORY.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COIL = os.environ.get("COIL") or shutil.which("coil")

# Programs that cannot be live as written, each with the text its build must
# stop with. Every struct of a live program carries a header (coexist 3, 7),
# so a program that asserts the size of a struct it has not frozen with
# `:layout` is told so by its own assertion (coexist 23, "C layout").
REFUSED = {
    "layout.coil": "static assertion failed: this one happens to also be 8",
}


def run(command, **options):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=300, **options)
    except subprocess.TimeoutExpired:
        return None


def main() -> int:
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "coil" / "src" / "examples"
    if not directory.is_dir():
        print(f"examples: no programs at {directory}; nothing checked")
        return 0
    checked, failures = 0, []
    with tempfile.TemporaryDirectory(prefix="live-examples-") as raw:
        for source in sorted(directory.glob("*.coil")):
            text = source.read_text()
            module = re.search(r"^\(module ([^\s)]+)\)", text, re.M)
            if not module or "(defn main" not in text:
                continue
            work = Path(raw) / source.stem
            (work / "plain").mkdir(parents=True)
            (work / "live").mkdir()
            (work / "plain" / source.name).write_text(text)
            (work / "live" / source.name).write_text(
                text[:module.end()] + '\n(import "live")' + text[module.end():])
            plain = run([COIL, "build", work / "plain" / source.name, "-o", work / "program", "--quiet"])
            if plain is None or plain.returncode != 0:
                continue  # not a program this toolchain builds on its own
            environment = dict(os.environ, COIL_NAMESPACE_ROOTS=f"{ROOT / 'src'}:{work / 'live'}")
            live = run([COIL, "build", work / "live" / source.name, "-o", work / "live-program",
                        "--emit-state", work / "live.state", "--quiet"], env=environment)
            checked += 1
            if source.name in REFUSED:
                said = "" if live is None else live.stdout + live.stderr
                if live is None or live.returncode == 0 or REFUSED[source.name] not in said:
                    failures.append(f"FAIL {source.name}: its live build was to stop with "
                                    f"{REFUSED[source.name]!r}\n{said[-1500:]}")
                continue
            if live is None or live.returncode != 0:
                reason = "timed out" if live is None else (live.stdout + live.stderr)[-1500:]
                failures.append(f"FAIL {source.name}: the live build failed\n{reason}")
                continue
            # run under the same name, since a program may print its own path
            shutil.copy(work / "program", work / "plain" / "run")
            shutil.copy(work / "live-program", work / "live" / "run")
            before = run(["./run"], cwd=work / "plain", stdin=subprocess.DEVNULL)
            after = run(["./run"], cwd=work / "live", stdin=subprocess.DEVNULL)
            if before is None or after is None:
                failures.append(f"FAIL {source.name}: a run timed out")
            elif (before.returncode, before.stdout) != (after.returncode, after.stdout):
                failures.append(f"FAIL {source.name}: the live program behaves differently "
                                f"(exit {before.returncode} and {after.returncode})")
    for failure in failures:
        print(failure)
    print(f"{checked} example programs as live programs, {len(failures)} failed")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
