#!/usr/bin/env bash
# Run every behaviour test: each tests/*_host.coil is a program that drives a
# live session with real edits and exits 0 when the program behaved as SPEC.md
# says (RULES.md 9).
#
# Usage: scripts/test.sh [NAME…]      (compiler from $COIL, else `coil`)
set -uo pipefail
cd "$(dirname "$0")/.."
COIL=${COIL:-$(command -v coil)}
[ -x "$COIL" ] || { echo "FAIL: no compiler (set COIL)"; exit 2; }
fail=0
tests=("$@")
[ ${#tests[@]} -gt 0 ] || tests=(tests/*_host.coil)
for t in "${tests[@]}"; do
  [ -f "$t" ] || t="tests/${t}_host.coil"
  out=$(COIL_NAMESPACE_ROOTS=src:tests "$COIL" run "$t" 2>&1); rc=$?
  if [ "$rc" = 0 ]; then echo "ok   $t"
  else echo "FAIL $t (exit $rc)"; printf '%s\n' "$out" | tail -25 | sed 's/^/     /'; fail=1
  fi
done
# The scenarios: tests/scenarios/*.scn, run by tests/scenarios.coil.
if [ $# = 0 ]; then
  out=$(COIL_NAMESPACE_ROOTS=src:tests "$COIL" run tests/scenarios.coil -- tests/scenarios/*.scn 2>&1); rc=$?
  printf '%s\n' "$out" | tail -40
  [ "$rc" = 0 ] || fail=1
fi
# The same scenarios against running programs: each is built ahead of time
# with its compiler state, started, and edited over nREPL (SPEC.md A3).
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/run.py tests/scenarios/*.scn tests/running/scenarios/*.scn 2>&1); rc=$?
  printf '%s\n' "$out" | tail -40
  [ "$rc" = 0 ] || fail=1
fi
# A program edits only from the state its own build wrote.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/state.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -8
  [ "$rc" = 0 ] || fail=1
fi
# A live program builds as any program does: without its state, and in a
# project with a checker of its own.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/builds.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -8
  [ "$rc" = 0 ] || fail=1
fi
# Real programs as live programs: Coil's examples, when that checkout is beside
# this one, must behave as they do built plainly.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/examples.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -20
  [ "$rc" = 0 ] || fail=1
fi
exit $fail
