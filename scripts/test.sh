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
if [ ! "$COIL" -ef "$PWD/scripts/test-compiler" ]; then
  export LIVE_COIL_COMPILER=$COIL
  COIL="$PWD/scripts/test-compiler"
fi
# each test's whole output, of which what follows prints the end
LOGS=${LIVE_TEST_LOGS:-$(mktemp -d)}
mkdir -p "$LOGS"
echo "each test's whole output: $LOGS"
python3() {
  local log rc
  log="$LOGS/$(basename "$1" .py).log"
  command python3 "$@" > "$log" 2>&1; rc=$?
  cat "$log"
  return $rc
}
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
# A program serves the requests nREPL clients send: integers, lists and
# dictionaries among their keys, split anywhere.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/protocol.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -8
  [ "$rc" = 0 ] || fail=1
fi
# A running program takes what its files say: `sync` sends the forms a save
# touched, one edit for all of them, and says what did not land.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/sync.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -20
  [ "$rc" = 0 ] || fail=1
fi
# A live build follows its files: a save lands with nothing sent to it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/watch.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -10
  [ "$rc" = 0 ] || fail=1
fi
# A migration waits in .live/migrations and is sent once, with its edit.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/migrations.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -12
  [ "$rc" = 0 ] || fail=1
fi
# An expression's value prints whether or not its type has Display.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/printing.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -8
  [ "$rc" = 0 ] || fail=1
fi
# What an expression leaves is retired by the next submission that lands.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/retire.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -12
  [ "$rc" = 0 ] || fail=1
fi
# What live says of a save and of an eval: the form to blame first, a held
# save's own forms, an eval's own imports.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/reporting.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -12
  [ "$rc" = 0 ] || fail=1
fi
# A change held over several saves is checked, and lands as one edit.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/hold.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -12
  [ "$rc" = 0 ] || fail=1
fi
# `coil check --profile live` says what a running program lacks of its files.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/gap.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -10
  [ "$rc" = 0 ] || fail=1
fi
# `live`, the command an agent's hooks run, against a running program.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/cli.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -16
  [ "$rc" = 0 ] || fail=1
fi
# A program written with live.api is live only in a build with the live
# profile and its state: otherwise it has no compiler, server or gates.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/devonly.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -12
  [ "$rc" = 0 ] || fail=1
fi
# A live program builds as any program does: without its state, and in a
# project with a checker of its own.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/builds.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -8
  [ "$rc" = 0 ] || fail=1
fi
# A defn* that carries a live value into a region is warned of as it builds.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/carried.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -6
  [ "$rc" = 0 ] || fail=1
fi
# A thread's entry or a callback that runs live code outside a region is
# warned of as it builds.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/outside.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A closure's body is live through its file; a change to its shape is left out.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/closures_sync.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A closure only a thread's local holds is built again by an edit too.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/closures_local.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# Closures made and given back by threads in and out of regions while edits land.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/closures_churn.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# nREPL's interrupt stops an expression that runs on.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/interrupt.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/interrupt_more.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# An interrupt cancels a compile: a comptime or macro that runs on, by eval
# or sync; a sync's form cancelled so is not sent again until it changes.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/cancel_compile.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What a constant computes at compile time follows the files: a sync that
# defines a function again computes again the constants that reach it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/sync_constants.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# Code run at compile time that calls live functions never leaves live's gate
# held: a panic, a paused function and an interrupt each end it cleanly.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/compile_thread.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# After an interrupted sync or land: a land is whole still, and a constant left
# behind is said to be.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/after_interrupt.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What an interrupt is answered is true, whenever it comes.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/interrupt_truth.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A thread's place at the gate goes when the thread ends: a program that
# serves many expressions keeps only the places of the threads it has.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/members.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# Code a thread may be running is not given back.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/reclaim_running.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What code stored in the program outlives the code: a string literal reads as
# it was stored after its function is defined again or deleted.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/kept_data.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A sync follows every file of the program, not only the one it was built
# from.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/sync_files.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# Code an eval sends that begins with (module NAME) is sent to NAME.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/eval_module.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# An eval is definitions or one expression; other code is refused in words about it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/eval_forms.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What follows an edit to compute constants again waits for the program as the edit did.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/follow_waits.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
  out=$(COIL="$COIL" python3 tests/running/follow_deferred.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A program that names `live.api` as `live`, as project.md says to, is edited as any other.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/api_named_live.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What Coil builds, live builds, and it runs as it does plainly.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/as_coil_builds.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A program with a checker or a transform of its own is edited as any other.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/own_metaprograms.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What is computed at compile time is edited as what it was computed with runs.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/computed_running.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# An expression that calls a paused function is answered `paused`, not left
# waiting; a thread of the program still waits.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/paused_eval.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# It waits there, and finishes with its defers once the function is defined
# again; an edit that only does that lands while threads are in their regions.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/paused_park.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A retype that would strand a parked thread is refused; an edit that only
# compiles a paused method again waits for the thread parked on it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/paused_more.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A global given another type lays nothing out anew: the edit does not wait
# for an expression parked on a paused function that reads it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/global_retype_parked.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What a file no longer defines is deleted by sync: a global and a constant
# too; one the program cannot delete is said to be pending; an eval's delete
# of what a file has is undone by the next sync.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/sync_deletes.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What a defn* calls is the newest function with the types it was compiled for,
# whatever edits its name has had; and it is compiled again as what it reads is
# laid out anew.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/versions.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A function value whose function takes or returns by value a type an edit lays
# out anew refuses the edit, unless a migration gives it the function as it is.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/function_values.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# An edit waits only for a thread that holds what it lays out anew, what the
# thread waits for can land ahead of it, and its client can stop it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/waiting.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# So does one for a thread that was given its pointer by a call in tail position.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/tail_held.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
  # and as a release, where LLVM makes a jump of more calls
  out=$(COIL="$COIL" python3 tests/running/tail_held.py --release "a pointer to a field" "with something after it that comes to nothing" 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1 | sed 's/^/release: /'
  [ "$rc" = 0 ] || fail=1
fi
# What Coil warns of in code that lands is said to who sent it, once.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/said_warnings.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A live release recurses as deep as Coil's own.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/deep_release.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# Edits of several clients at once: in turn, and what one waits for is its own.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/turns.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A program that compiles in a session of its own is edited all the same: live waits
# while Coil compiles for it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/busy_compiler.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A function an edit pauses goes on once an edit undoes that one.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/undo.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A program whose modules have (export …) lists is edited as any other.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/exports.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A live function's own storage is its own whatever edits it has.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/own_storage.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# Storage that starts with a function's address, under an edit that lays a type out anew.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/code_storage.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# It is the same storage however the function asks for it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/storage.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A type laid out anew in the edit that defines again what returns it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/returned.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A map that is empty as the type of its keys is laid out anew.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/empty_maps.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A value right where a list's storage ends is not taken for its end.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/list_end.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What a macro writes in an argument of `+` of three is seen as anywhere.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/arguments.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A trait is edited in a program with generics bounded by it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/bounded.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What an edit leaves to be compiled later is the program's as any function is.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/left_later.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What owns something is dropped by the program alone, whatever is edited or shown.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/owners.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What a build costs is in step with the program.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/build_size.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A type laid out anew in a program with a trait whose methods name it.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/trait_types.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What is computed at compile time as a type is laid out anew.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/computed.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A constant has the value its source gives it, whatever it is computed from.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/constants.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A call is answered as of when it was sent, and a region is never split.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/call_order.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A function value of a generic's instance calls the generic as it is.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/generic_instances.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A struct with a trait impl, laid out anew in a program of two files.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/trait_files.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A trait in one module, and what takes its trait objects in another.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/trait_far.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# What a file writes twice is not sent, and the program keeps what it has; a
# type's methods in several inherent impls are one impl.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/sync_twice.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# A thread's entry an eval defines is said to be defined, and warned of when it
# calls live code outside every region.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/eval_entries.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# An extern changed waits on a restart and blocks nothing; one removed stays.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/sync_externs.py 2>&1); rc=$?
  printf '%s\n' "$out" | tail -1
  [ "$rc" = 0 ] || fail=1
fi
# Memory across many edits: a function defined again keeps what it costs
# bounded; a type laid out anew is held to a budget until Coil gives back the
# instances made at its retired versions.
if [ $# = 0 ]; then
  out=$(COIL="$COIL" python3 tests/running/soak.py 300 2>&1); rc=$?
  printf '%s\n' "$out" | tail -6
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
