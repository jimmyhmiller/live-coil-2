# The semantic

The semantic is **coexist**, as written in [`spec/coexist-spec.html`](spec/coexist-spec.html)
(draft 1, 2026-09-27, copied unchanged from `live-typed/model/docs/`), with the
amendments below. Where an amendment and the draft disagree, the amendment
wins. Where neither decides something, it is undecided: ask Jimmy
(RULES.md §8).

Both files are locked. Changing either is Jimmy's decision, not part of any
station's work.

## A1. Callers that no longer compile pause

Decided by Jimmy, 2026-10-01 ("Coexist, but callers pause"), using the
answers he gave for `fn-var-pause` in live-typed on 2026-09-24.

This replaces *kept code* in coexist §5 step 9 and §18.6 for functions.

- When an edit leaves an existing function's unchanged code no longer
  typechecking (a callee's signature changed, a field it reads was removed or
  retyped, a variant it matches was added with no wildcard, and so on), that
  function's var is set to **`__pause`**, typed as the function's last
  accepted type. Its old code is not installed in the var.
- Calling a paused function parks **only the calling thread**
  ("Only that thread"). The thread waits until that function is redefined
  and typechecks. Then the call proceeds into the new code. Resubmitting the
  function unchanged counts as redefining it, and typechecks it again.
- A frame already running in the old code finishes running the old code
  ("Calls the old F"). Its next calls go through vars as usual.
- A function value or closure of the old type that calls the edited function
  calls the old code it reaches through the var's history, as coexist §18.2
  and §18.3 say ("Calls old F").
- The same rule applies when the edit is to a struct, sum type, or global
  ("Pause rule for struct edits: Yes, same rule").
- Data waiting (coexist §11) is unchanged: a frame that is already running
  and meets a value it cannot represent waits.
- An edit that would pause functions is not rejected. It reports which
  functions it paused and why (Coil's diagnostic for each).

## A2. Callers that still compile are recompiled

Decided by Jimmy, 2026-10-01 ("Recompile it").

- When an existing function still typechecks against the edited program but
  its compiled form would differ, it is recompiled from its accepted code
  and installed in its var in the same transaction (coexist §18.6's
  recompile rule).
- Which functions are candidates comes from Coil (`coil.meta/dependents`,
  `dependent-closure`), never from source text (RULES.md §2).
- Whether a candidate's compiled form differs is decided from what its
  lowering used (the slots it reads, the var-cell types it calls through,
  constant values, generic instances), recorded from Coil's checked model
  when it was lowered. Under the indirections of RULES.md §3, most edits
  change none of these. Adding a field recompiles no reader. Changing a
  function's body recompiles no caller.
- A candidate that no longer typechecks pauses (A1).

## A3. Forms arrive over nREPL

Decided by Jimmy, 2026-10-01 ("nREPL"). The transport is Clojure's nREPL
protocol (bencode over loopback TCP), as in `coil-experiments`'
`src/experiments/live-repl`. The details below are the contract the gates
and tests use.

- A program becomes live by importing `live`. It starts the server with
  `(live/start-nrepl! "127.0.0.1" PORT)`, which serves on a background
  thread and returns. `PORT` 0 picks a free port. The bound port is written
  to `.nrepl-port` in the program's working directory.
- `eval` takes `code`: one top-level form (a definition, which becomes the
  new version), or an expression (run on a new thread against the program as
  it is, with its printed value returned as `value`). Every reply ends with
  status `done`.
- An accepted definition replies with `value` a one-line description of what
  it did: defined, redefined, migrated, recompiled (names), paused (names).
- A rejected edit replies with status `eval-error` and `done`, `ex` set to
  its category (`does-not-compile`, `needs-migration`, `old-code-in-use`,
  `not-implemented`), and `err` set to the reason. For `does-not-compile`,
  `err` is Coil's diagnostic, unchanged (RULES.md §5).
- `not-implemented` (decided by Jimmy, 2026-10-02) is for an edit the
  semantic covers but live does not support yet (a type change, a struct
  edit, a migration, before the work that builds it). `err` names the kind of
  edit and says live does not support it yet. It is never used for an edit
  the semantic rejects, and an edit that gets it changes nothing.
- `describe`, `clone`, and `close` behave as in nREPL.

## A4. The oracle

Decided by Jimmy, 2026-10-01 ("Regenerate from the model"). The expected
behaviour of each matrix scenario is what the live-typed model computes under
a coexist + pause composition built from the decisions above. That
composition does not exist yet. Until it does, behaviour tests are written
from this spec, and each one cites the section it checks.
