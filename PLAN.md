# Plan: live package, nREPL, same-type function edits

Status: blocked on identifying or adding supported attachment to the running
ordinary program. This is a partial plan, not authorization to implement a
workaround. No live implementation has been built.

## Behaviour and decisions

SPEC.md A3 requires `(import "live")` and
`(live/start-nrepl! "127.0.0.1" PORT)` to make the existing program live.
The server runs on a background thread, returns, and writes its actual port
(including for PORT 0) to `.nrepl-port`. Transport is loopback TCP/bencode;
describe, clone and close follow nREPL. Eval accepts one top-level form or
an expression. Expressions run on a new thread and return their printed value.
Every reply ends with done. Accepted definitions describe defined/redefined
behaviour. Rejected definitions return eval-error and done, an ex category,
and err. Coil errors use does-not-compile and the unchanged diagnostic.

Same-type function replacements update a stable var so callers already compiled
see the new body (coexist §§18.1–18.3). Running frames finish their entered
implementation and their subsequent calls use vars (§18.5). A body edit does
not recompile callers (SPEC.md A2, RULES.md §§1–3). Failed edits change nothing
(coexist §2 I6, §5, §19.1). Memory must remain bounded (§2 I7, §20).

Type-changing redefinition and A1/A2 pause/recompile transactions, struct and
sum edits, globals and migrations are later briefs. Return not-implemented,
with the edit kind in err, without changing anything (A3). Initial ordinary
structs and stdlib generic use must continue working; ordinary-coil is expressly
required by this brief and RULES.md §4. This does not authorize type evolution.
Generic function replacement must not silently use coil.repl's documented
policy of leaving earlier specializations unchanged: coexist §18.3 requires
updating existing instances. Its implementation is not established here.

No outstanding question about the rejection category: A3 resolves it.
The blocking question is a compiler facility, below, rather than a choice of
semantic behaviour.

## Intended mechanism and its unresolved prerequisite

Initial import of live must register a Coil metaprogram that lowers ordinary
runtime functions to stable typed var cells and calls through them. Coil's
`coil.repl/var-module` and `coil.repl/publish` provide a starting point for
same-signature publication, subject to checking their lowering against §18.
There is no field-slot evolution in this brief. An edit compiles the submitted
function implementation and necessary publication support, never earlier
callers or the original program. Never save/replay source or emit renamed
copies of old bodies (RULES.md §§1–4).

The incremental compiler must share the host's accepted checked declarations,
publication identities and actual var addresses. `jit-session-new` alone does
not do this in the experiment below. Loading the original sources into another
session would violate the brief; a string-keyed C ABI bridge is forbidden.
No alternative has been implemented.

Compiler facts must come from `coil.meta/dependencies`, `dependents`,
`dependency-closure`, `dependent-closure`, and `coil.primitive/type-of`,
`code-decl`, `binding-of`, with Coil's checker. Queries describe dependencies,
not a decision to recompile. Preserve original Code nodes/source locations in
lowering. Use Coil's reader, never a private reader. Compilation/publication
is transactional; `jit-diagnostic` is the diagnostic source, not a message
classifier. Serialize compiler calls as `coil guide jit` requires. Printing,
thread dispatch, form classification, unsupported-edit rejection before
publication, and safe reclamation still require experiments once attachment
is resolved. None is claimed verified here.

## Evidence and compiler question

Read `coil guide`, `coil guide jit`, `coil guide metaprograms`,
`coil namespace coil.meta`, `coil namespace coil.jit`, and
`coil namespace coil.repl`. Installed version:

```
$ coil --version
coil 0.1.0 (commit 9de8122775ed, 2026-10-02)
```

The existing self-contained reproduction is `bugs/host_attachment.coil`.
It enables `coil.repl/var-module`, defines f=1 and caller=(f), creates a fresh
SDK session, attempts to call caller in the same namespace, publishes f=2 in
the session, checks JIT f=2, and calls the host caller again.

Rerun from this workspace:

```
coil run bugs/host_attachment.coil > bugs/host_attachment.out 2> bugs/host_attachment.err
```

The run returned 0 (the reproduction reports results rather than asserting).
Recorded stdout includes:

```
host-before=1
lookup=1
lookup-diagnostic=error: in 'experiment.host-attachment.__coil_jit_entry_1': call to undefined function 'caller'
  --> <jit entry>:1:46
edit=0
jit-check=0
host-after=1
```

Full diagnostic, including source line and caret, is in the .out and .err files.
The successful edit/check establish JIT replacement acceptance, but establish
neither host attachment nor edit compile scaling. The experiment demonstrates
that this fresh-session approach fails to connect to the host. It does not
prove no other API exists. `coil namespace coil.jit` emits no API docs; inspecting
`src/stdlib/jit.coil` in the Coil checkout with `rg -n 'attach|host|adopt'`
found no matches. That search is evidence of inspection, not an impossibility
proof.

Existing report: [coil-bugs/cqhaqyh3y2c](pad://coil-bugs/cqhaqyh3y2c),
“live-coil-2: JIT cannot adopt the running host's checked environment and var
cells”. The pad explicitly marks the broad gap claim UNVERIFIED by Jimmy.
This run adds current reproduction evidence; it does not override that status.
Need a supported attachment API that satisfies A3 and reaches host var cells,
or the Coil change implementing it. RULES.md §6 requires stopping here.

## Tests for the implementation station after unblocking

All tests send real forms over nREPL to real Coil programs (RULES.md §9).

1. fn-body-scale: for N=5,80,400 define f0=1 and fi=(f{i-1}), start nREPL,
   eval f{N-1} (1), submit f0=2 with identical signature, eval f{N-1} (2).
   Use Coil JIT trace to verify only the submitted function body is checked
   and emitted, with constant publication work independent of N. Check A2,
   coexist §§18.1–18.2, RULES.md §§1/3.
2. diagnostic-verbatim: host f=1 and caller=(f). Submit an ill-typed same-type
   f returning a string instead of i64. Reply ex=does-not-compile, statuses
   eval-error/done, err exactly Coil's diagnostic from the same input path
   and location. caller still returns 1. Submit corrected f=2; caller returns
   2. Check A3, coexist §19.1 and I6, RULES.md §5. Comparison must include the
   source line/caret, not just diagnostic text fragments.
3. ordinary-coil: host defines Point with an i64 field; a function builds an
   ArrayList of Point using ordinary stdlib APIs and returns a field. Eval it,
   replace a same-type helper it calls, eval again and see the new helper
   result while struct/container behaviour remains correct. Check RULES.md
   §4, A3 and coexist §18.2. Select exact APIs from coil namespace, not guesses.
4. Transport: start with PORT 0; read .nrepl-port, describe, clone, eval 42
   (value 42/done), define a new function, call it from an expression, close.
   Keep the original host doing observable work while requests run. Check A3.
5. Unsupported edits: host f=1, Point, a sum and a global. Submit a signature
   change, a struct edit, sum edit, global edit and migration separately.
   Each returns not-implemented/eval-error/done naming its kind; probes verify
   prior behaviour remains. Check A3 scope boundary and I6.
6. Function values and frames: retain a same-type function value/closure
   calling f; after replacing f, both see the new body. Hold an already entered
   f frame across replacement; it finishes its old body and its later calls
   use current vars. Check §§18.3/18.5 with synchronization, not timing guesses.
7. Churn: many same-type edits while calls run; each result matches an accepted
   version, retained code/metadata stays bounded after safe reclamation, and
   active frames are not freed. Check §2 I5/I7 and §20. This needs explicit
   compiler lifetime evidence before any reclamation design is approved.

## Validation of this station

`sh /Users/jimmyhmiller/Documents/Code/projects/coil-factory/factories/live-coil/gates/gate.sh --invariants`
returned 0: locked files unchanged, existing tests unchanged, no banned src
mechanism, gate passed. The behavioural probes are not implemented or passed.
