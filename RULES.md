# Rules

live-coil-2 makes ordinary Coil programs live: you change a running program
the way you change a Clojure program at the REPL, by sending it one form, and
the program keeps running with your change. The difference from Clojure is
that Coil is statically typed, compiled, and has no garbage collector, so
every edit has to stay type-safe and memory has to stay bounded.

Every attempt before this one got the semantic right in places and then built
the edit pipeline out of the mechanisms below, which Jimmy ruled out. These
rules are not style. Work that breaks one is rejected, however well it scores.

## 1. A change is a submitted form

> "You know if something changed because somebody submits it and evals it.
> That is all that it means for something to change."

> "We're never, ever, ever submitting whole programs. We're always
> submitting a single function, a single struct definition, etc."

- An edit is one top-level form (or a small explicit batch) sent to the
  running program. Evaluating it is the new version. Nothing else changes.
- The program is never resubmitted, regenerated, re-read, or recompiled as a
  whole. Compile work for an edit is proportional to the edit (plus the
  dependents rule 2 allows), never to the size of the program.
- There is no stored copy of the program's source that edits are spliced
  into. There are no generation modules (`M__gN`) holding a fresh copy of
  the program.

## 2. Dependencies come from the compiler

> "If something depends on another thing, the compiler tells us that. If
> it doesn't, you need to tell me that it doesn't."

- What depends on what comes from Coil: `coil.meta/dependencies`,
  `dependents`, `dependency-closure`, `dependent-closure`, `type-of`,
  `code-decl`, `binding-of`, and the checker. Nothing is approximated.
- Never compare source text, normalized source, or fingerprint strings to
  decide whether something changed or what it affects. Never scan source
  text for names.
- Old code is never kept alive by re-emitting its source (renamed or not).
  Old code keeps running because its compiled code is never replaced.

## 3. Indirection, not recompilation

> "You see how I did this whole var thing for functions? That's because I'm
> not stupid and I realized that I don't want to have to go find every single
> function that refers to a function and make it work. I used indirection
> instead. Now give me a design for all of our types that give us the same
> thing."

> "If the callers still type check, why would they need to be recompiled???"

- Calls go through var cells. Field access goes through slots that never
  move, behind a guard. Migration happens on access, not in a stop-the-world
  pass.
- A function is recompiled only when Coil reports it depends on what changed
  and its compiled form actually differs. Adding a field to a struct that 80
  functions read recompiles none of them.

## 4. It is just Coil

> "I did not want a fake language. The whole point is to make a meta program
> for coil."

> "This is a meta program that you can call with --use. It must work for
> general normal coil."

- live is a Coil metaprogram. It rewrites each submitted form into ordinary
  Coil, which Coil's own checker and JIT compile. There is no separate
  runtime layer, no interpreter, no VM, and no C ABI keyed by strings.
  Support code the lowered program calls is ordinary Coil in this package.
- No private reader. Every form goes through Coil's reader. Forms Coil has no
  syntax for (field defaults, migrations, deletion) are ordinary Coil macros
  in this package, usable from plain Coil.
- Ordinary Coil has to work: standard-library generics such as `ArrayList`
  of your own structs, `HashMap`, `Option`, slices, closures, traits.

## 5. Coil's diagnostics are Coil's

- A submitted form with an error gets Coil's own diagnostic, byte for byte,
  with its file and line. Never reword, reclassify, or pattern-match Coil's
  messages. A mistake in the user's program is never reported as an internal
  error of live.

## 6. When Coil cannot do it, stop

- If the semantic needs something Coil does not provide (a dependency edge it
  does not report, a redefinition it refuses, freeing one implementation's
  native code), do not emulate it. Write it up in the `live-coil-factory-bugs`
  pad, in the format its first cell gives, with a minimal reproduction, and
  finish the station `blocked` saying what is missing.
- An emulation of a missing compiler feature is a rejection, however well it
  works.

## 7. Never invent a value, never fake success

> "I would much, much rather migration than just shove random bytes."

- A new field's value comes only from a migration, a lossless conversion, or
  a declared default. Otherwise the edit is rejected (needs migration) or old
  code waits.
- Anything unimplemented fails loudly with a clear message. No placeholder
  that returns a default, no silent fallback, no swallowed error.

## 8. The semantic is Jimmy's

- `SPEC.md` is the semantic. It decides what every edit does.
- Anything it does not decide is a question for Jimmy: finish the station
  `blocked` with the question. Never pick an answer and build on it.

## 9. Tests test behaviour

- A test is a real Coil program that receives real edits over the REPL and
  checks what the program does: its output, and whether it finished, waits, or
  rejected the edit. It never checks the wording of a reference model's
  messages or its internal counts.
- Existing tests are never deleted, weakened, or rewritten to pass. A test
  that is wrong is a question for a person.
