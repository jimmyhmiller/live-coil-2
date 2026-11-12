# live-coil-2

Live, Clojure-style single-form updating for ordinary Coil programs: a Coil
metaprogram (`(import "live")`) under the coexist semantic with pausing
callers. Built by the `live-coil` factory in `coil-factory`.

- [Rules](RULES.md), [semantic](SPEC.md), [coexist draft 1](spec/coexist-spec.html)
- Project pad: [live-coil-2](pad://live-coil-2)
- Previous attempt (reference only): `../live-coil`, audit in [live-coil](pad://live-coil)

## Using it

A program that loads `live` is live as a whole: every module of it, the
toolchain's library excluded (the compiler says which files are the
library's). One `(import "live")` anywhere does it, or `coil build --use live`.
The module that serves nREPL imports `live.nrepl` as well:

```coil
(module app)
(import "live")
(import "live.nrepl")
(import "coil.io" :use *)

(defn greeting [] (-> i64) 1)

(defn main [] (-> i64)
  (println "nREPL on {}" (live/start-nrepl! "127.0.0.1" 0))
  …)
```

Build it with the compiler state the running program edits from, and run it:

```sh
COIL_NAMESPACE_ROOTS=path/to/live-coil-2/src:. \
  coil build app.coil -o app --emit-state app.state
./app                       # the port is also in .nrepl-port
```

The state file is found at `<executable>.state`, or where `LIVE_STATE` says. It
belongs to that build: a session refuses one written by another.

Over nREPL (`eval`, with `ns` the module; without it, the module that started
the server):

- A definition is one edit. The reply's `value` says what it did, such as
  `((redefined greeting))` or `((retyped F) (paused G "in 'app.G': …"))`.
- An expression runs on a thread of its own and replies with its value as `{}`
  prints it.
- A refused edit replies `eval-error` with `ex` its category: `does-not-compile`
  with Coil's diagnostic, or `not-implemented` for a change to a trait, alias,
  global or constant the program already defines. When the
  program's state file is missing or is another build's, every `eval` replies
  `state-unavailable` and says where it looked.

What is live: every `defn` of the program (generic or not, with pattern or
constant type parameters), every method of its impls, every struct and every
sum. A
`defn*`, a function that takes or returns `Code`, and a function with a calling
convention of its own (`:cc`) are compiled as written.

### Changing a struct

Send the struct again with other fields. The reply says `(changed Point)`, and
then what became of each function and method that uses the struct:
`(recompiled area)` when it still typechecks, `(paused sum "…")` when it does
not. A paused function waits for a definition that does.

- The struct's objects stay the size they were, and a field it keeps (same name
  and type) stays where it was. So the objects the program already holds, in
  the heap, on a stack, inside other structs and in collections, are objects of
  the changed struct, and code compiled before the edit and after it read the
  same ones.
- A field the edit adds is zero bytes in every object built before the edit.
  Nothing runs to give it a value.
- A removed field's bytes are left unused, and a field whose type changes is a
  new field.
- Every struct is built with spare room after its fields: 16 bytes, or 8 bytes
  for every two fields when that is more. That room is all a session has. An
  edit that needs more is rejected, and so is a field aligned more strictly
  than the struct was built with; build the program again to get either.
- Adding a field stops every construction of the struct from typechecking, so
  the functions that construct it are paused until they are sent again.
- The impls and derives of the struct are declared again for it. A derive of
  the struct written in another module is not.
- A struct that fixes its own layout (`:layout`, `:size`, `:align`), has hidden
  fields, is generic, or is passed to or returned from an `extern` by value is
  left exactly as written, and an edit to it is `not-implemented`.
- A field's type has to be one the program already has: define a new type in
  one edit and add the field in the next. An edit changes the structs of one
  module.
- A struct that is written to a file or a socket as its bytes is bigger in a
  live build than in a plain one.

### Changing a sum

Send the sum again with more variants after the ones it has. The variants it
has stay as they are, in their order, so the values the program holds are the
values they were. A match that does not cover a new variant is paused; one with
a default arm is recompiled.

- The sum's values stay the size they were. A new variant that holds more than
  the sum has room for is rejected: a sum has no spare room of its own, only
  what its largest variant takes.
- Changing or removing a variant the sum has is `not-implemented`, and so is
  any edit to a generic sum.

### Giving existing objects their values

A struct says how much spare room its objects have with `:live/room N` (8-byte
words) where it is defined; without it a struct has room for two words, or half
as many as it has fields. The objects a program has built cannot grow, so an
edit that needs more is rejected.

`(live/migrate BODY…)` is a top-level form of an edit. BODY runs once as the
edit lands, after its definitions are in place. It is where an edit that adds a
field gives the objects the program holds their values: Coil's structs are
values, copied and stored inline, so only the program knows where its objects
are.

    (defstruct Particle :live/room 4 [(x i64) (y i64) (hue i64)])
    (live/migrate
      (for [i 0 (len (load (world)))]
        (set! (.hue (elem (world) i)) 20)))

`(live/old TYPE FIELD AT)` reads FIELD of the object AT as it was before this
edit removed it or gave it another type. Use it in the migration of that edit:
an object keeps the old bytes only until code compiled after the edit builds
it anew.

`(live/steady BODY…)` marks what must see one version of the program, a frame
or a request: no edit lands while BODY runs. An edit sent meanwhile lands when
BODY ends, or where its thread stopped on a paused function. A program without
it gets edits between any two of its instructions.

- A migration that calls a paused function waits there, as any thread does.
  The edit that redefines the function has to come over another connection.
- Program state belongs in a `def`. A function that owns static storage
  (`alloc-static`) gets new storage when it is recompiled.
- A struct passed to C by value in a function pointer type written inside a
  macro is not seen as a C struct: give it `:layout (layout/C)`.

### The demo

`demo/run.sh` builds and starts the bouncing balls (`demo/src/balls`, a native
window) and its editor (`demo/editor`): the scene's source, seven steps to
apply in order (`demo/steps`), and any number in the source drags. Both windows
are Coil on Veneer (`../veneer`).

An edit that changes a struct or a sum is three submissions, which `live.edit/submit!`
makes (the nREPL server uses it): the edit, refused with what `live` has to
know; a probe that answers with the sizes and offsets the program has; and the
edit again with those numbers.

## Tests

`scripts/test.sh` runs everything:

- `tests/*_host.coil` and `tests/scenarios/*.scn` in a compiler session
  (`tests/scenarios.coil` is the runner);
- the same scenario files against built programs over nREPL
  (`tests/running/run.py`: a scenario's first edit is the program), and the
  ones that need a built program (`tests/running/scenarios/*.scn`);
- Coil's example programs built as live programs, which must behave as their
  plain builds do (`tests/running/examples.py`, when `../coil` is there).

Plan, measurements and open decisions:
[coil-live-compiler-plan](pad://coil-live-compiler-plan).
