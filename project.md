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
library's). A module that registers a checker or a transform is made live too. One `(import "live")` anywhere does it, or `coil build --use live`.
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
belongs to that build: a session refuses one written by another. It is read when
the first request comes, and what was read is given back once the session has
adopted it: the session has its own copy (150 MB for a small program). A
program that has not got its state looks for it again at each request, and one
that follows its files follows them once it has it. A build
without `--emit-state` (`coil build`, `coil run`, `coil test`) is the program
compiled as written; its server answers every `eval` `state-unavailable`.

Over nREPL (`eval`, with `ns` the module; without it, the module that started
the server):

- A definition is one edit. The reply's `value` says what it did, such as
  `((redefined greeting))` or `((retyped F) (paused G "in 'app.G': …"))`.
- Definitions sent together are one edit: all of them land, or none. A call of a
  macro that defines something may be among them, so a form after definitions
  that is an expression is refused by Coil, as no definition. live adds a note
  before Coil's diagnostic that names the form and says to send it by itself.
  An expression with other forms after it is refused (`not-implemented`), and
  nothing of it runs. Only comments is answered `()`, as no code is.
  Code that does not read is refused with the reader's diagnostic, at the line
  it was written on.
- What uses Code (a quote, `primitive/code-count`), or calls a function that does,
  exists only while compiling. An expression that does is refused with Coil's
  reason, which Coil gives of what a submission's entry reaches: live submits
  the expression again with an entry that reaches it and always rejects
  (`live/reaching`). `(comptime …)` computes with such a function. One that the
  program has is not given again while it runs, whatever the new one does: its
  cell was never published, and an edit that writes it would publish it with the
  function it starts with. The edit is refused, and a note names the function. The
  compiler could say since round 74 which functions these are
  (`primitive/compile-time-only`), and the user decided that the refusal stays
  (2026-12-04, c8bimhjx9rx).
- An expression runs on a thread of its own, with the program to itself: no
  thread of the program is inside a region while it runs (it waits for the
  frame to end, as an edit does), so it may read and change what the program
  holds without racing it. It replies with its value. It is
  printed by a printer live makes from its type: the expression is first
  checked, not run, as the subject of `(rt/printer-of VALUE)`, which live's
  transform replaces with the printer's source (from `type-of` and the type's
  fields and variants), and then it runs once with that printer. What has
  `Display` prints as `{}` prints it; a struct with none as `(Todo :title "a"
  :done false)`, a sum as its variant, a pointer to a struct as `&` and what
  it points at, what has `Debug` (inside a value) as `{:?}` prints it, and
  anything else as `#<TYPE>`. A list (a slice that is not text, an array, an
  `ArrayList`, a `FixedList`) prints as `[…]`, at most 100 of its elements
  and then `… N more`: an `eval`'s integer `print-length` says how many (-1
  all), and `LIVE_PRINT_LENGTH`, where the program runs, how many when the
  request does not say. `live eval --print-length N` sends it. A `HashMap`
  prints as its own `Display` does, all of it.
- An expression may come after `import` forms, for its own use:
  `(import "coil.alloc" :as alloc) (alloc/malloc-allocator)`. They are
  compiled with it, in its module. Coil keeps a module's imports, so the
  module has them from then on; the reply says so first, as what the request
  wrote to standard error (`err` before the reply that is `done`). They are
  not drift: no file needs them, and a restart, which builds from the files,
  does without them. Code that is only imports is an edit, as before.
- `file`, `line` and `column`, as an editor sends them, say where the code is
  written. Coil's diagnostic for a mistake in it then names that file, line and
  column. Without them it names the submission (`<jit>`).
- A refused edit replies `eval-error` with `ex` its category: `does-not-compile`
  with Coil's diagnostic, or `not-implemented` for a change to an alias the
  program already defines (a constant is defined again, and what reads it is
  compiled again). `needs-migration` is an edit a pointer the program holds
  refuses (see "Pointers" below), and `old-code-in-use` one a thread parked on
  a paused function refuses (see "Threads"). When the
  program's state file is missing or is another build's, every `eval` replies
  `state-unavailable` and says where it looked.

What is live: every `defn` of the program (generic or not, with pattern or
constant type parameters), every method of its impls, every struct and every
sum. A
`defn*`, a function that takes or returns `Code`, and a function with a calling
convention of its own (`:cc`) are compiled as written.

### Editing the files

The files a live program was built from are what you edit: the running
program takes what they say. nREPL's `sync` (with `file`, one file; without,
every file of the program) reads them from disk and sends the program, as one
edit, the top-level forms it does not have: each form that reads differently
from every form the program has of the file (as Coil's reader reads it, so
spacing and comments are no change; Jimmy's ruling of 2026-11-24 on RULES §2:
sync may match forms by source to decide what to send, as the compiler still
decides what a change means), and a `(live/delete NAME)` for a definition a
file no longer has. What the program
has of each file starts as the exact text the build compiled, which its state
keeps (`jit-env-source-text`). A form is sent where it is written, so Coil's
diagnostic for it names its file and line. The reply's `value` is a list of
records:

- the edit's own, such as `(redefined f)`, `(changed Box)`, `(deleted g)`;
- `(pending FILE LINE NAME DIAGNOSTIC)` for a form that did not compile: the
  forms that do land without it, and it is sent again by every later `sync`
  until it lands;
- `(kept FILE FORM)` for what the program keeps though its file no longer has
  it, and no edit takes away (an impl, a `derive`): it goes when the program
  starts again;
- `(restart FILE LINE NAME)` for a changed `defn*`, macro, or function with a
  calling convention of its own, which is not sent: live does not give a
  running program another (what was compiled against it calls it directly
  and would keep the one it has; a C caller holds a `:cc` function's address,
  and a macro's uses are expanded already), so the program runs the one it
  started with until it restarts. Coil could retire it and define it again;
  live chooses not to (Jimmy, 2026-11-24). Until the restart the program
  lacks what its files say: `live sync` exits 1, and the Stop hook says so
  once;
- `(rejected CATEGORY DIAGNOSTIC)` when what was left to send did not compile
  and no one form of it could be left out. It comes after the `pending`
  forms left out before it (their diagnostics come first: what is left may
  fail only for lack of them, as a sum's `Open` is in two sum types while the
  old sum, whose new one waits for a `live/becomes`, still has it), and is
  followed by a `(with-rest FILE LINE NAME)` for each form that did not land
  with it, which has no diagnostic of its own. A form that names nothing (a
  `derive`, a macro's call) is named by what it is: `derive Eq Status`;
- `(unreadable FILE LINE COLUMN MESSAGE)`, `(module-changed FILE WAS NOW)`,
  `(no-module FILE)`, `(gone FILE)`, `(not-in-program FILE)` for a file
  nothing was taken from.

A migration (`live/init`, `live/becomes`, `live/migrate`) describes a change,
not the program, so it isn't in the program's files. It waits in
`.live/migrations/NAME.coil` (a `(module …)` form, then the migration), in the
directory the program runs in, and `sync` sends it with the edit it is for:
after the definitions of its module that the edit sends, located at its own
lines. Once the edit lands, it moves to `.live/migrations/applied/` and is not
sent again. One that does not compile waits, with Coil's diagnostic, as
`(pending-migration FILE DIAGNOSTIC)`, and so does a struct edit that needs it.
Migrations are sent in the order of their names. A `live/init` or `live/becomes`
for nothing the edit changes (a field it does not add or retype, a variant it
does not remove or change) is refused at that form, whoever sends it: dropping
it would lose what its author meant.

A definition sent with `eval` that no file says is *drift*: it runs, and a
restart, which builds from the files, would not have it. Every `sync` reply
says each as `(drift MODULE NAME)` until a file of the program says it (a save
whose form lands, or a file that already has the form as it was sent), or until
the program no longer has it: a sync deletes it with its file's form, or an
`eval` deletes it.

After each sync, and each `eval` that defines something, the program writes
`.live/status` beside `.nrepl-port`: its process, the save of each file its
last sync read (a hash), what that sync left pending or kept, the drift, and
the migrations that wait. `live.check` is a checker that reads it.
`coil check --profile live`, with `live.check` in the profile's `use`, warns
at each form the running program lacks (with live's reason: a migration it
waits for, say), at a file whose save it has not taken yet, at drift, and at a
migration that did not land. They are warnings, so whether the files compile
is still only Coil's to say. A checker runs only on a program that checks, so
a form that does not compile gets Coil's error and nothing else. A status is
read only while the program that wrote it runs.

live's own modules (`live`, `live.*`) are not followed: they are what makes
the program live, not the program.

A save that imports a module the program has no file of brings that module's
file in, found as the build's loader finds it (`jit-env-namespace-file`, from
the roots the build scanned, which the state keeps, so it works wherever the
program runs): it is sent whole with the save, what it imports that is new
comes too, and it is followed from then on. A relative path the build named
is found the same way. A `file` sent to `sync` is read as the program reads
it, so a client names it whole (`live` does).

A module's forms are sent after those of the modules it imports, the order
the build reads them in. A module's imports in the running program only add
up: an import a file narrows or drops is still in the program until it
restarts, and `coil check` says what no longer resolves in the files.

A change that is only whole after several saves (a variant and every match
on it, a signature and its callers) can be held. nREPL's `hold` holds the
program's files: from then on a `sync` compiles what they say as an edit
that lands whole would (`live/commit-whole`: a function the edit would pause
is its error), as a candidate it throws away (`jit-prepare-with-entry!`, then
`jit-abort-prepared!`), and answers `(holding)`, a `(held FILE LINE NAME)` for
each form that compiles and would land, after `(asked FILE)`, the file the
sync names (`live` answers a save with what of that file is held, and how
many forms of other files are), and the usual `pending` for each that does not; a function it would pause is said in the diagnostic (`b would have
to pause, as it no longer checks against it: …`). Nothing lands and nothing
pauses, and the program's own watcher sends nothing. `land` lets the files go
and syncs, so all of it lands as one edit, whole or not at all: when any of
it does not land, none does, the files are held still, and the reply ends
`(holding)`. A save that imports a module with a file of its own is checked with
that file while held, and lands with the rest.

A live build made with `live.api` and the profile below follows its files by
itself: every 200 ms it reads them, and a file that reads the same twice since
it changed is synced, which also sends again whatever was pending. What it
did goes to standard error (`live: sync ((redefined step))`). A save made
while a sync compiles is sent by the next: the watcher goes by what the last sync
read of each file. `LIVE_WATCH=0`
turns that off; a program that calls `live/start-nrepl!` itself follows its
files when `LIVE_WATCH=1`.

### Working with an agent

`tools/live` is a command for a person or an agent working on a running
program (`coil install` there puts `live` in `~/.local/bin`). It finds the
program by the nearest `.nrepl-port` at or above the directory it is asked
about.

- `live sync [FILE]`: sync, and say what the program took and what it did
  not; exit 0 when it has everything the files say, 1 when not, 2 when no
  program answers.
- `live eval EXPR [MODULE]`: evaluate in the running program.
- `live hold`, `live land`: hold the files while a change spans several
  saves, then land it as one edit. The Stop hook lands a hold the turn left.
- `live interrupt`: cancel what the program compiles now, a `comptime` or
  macro that runs on, whoever sent it (a hook's sync, the watcher's); a
  sync's form cancelled so is not sent again until it changes.
- `live hook`, `live session-start`, `live stop-hook`: Claude Code hooks.
  After each Edit or Write of a `.coil` file, the program syncs that file, and
  the agent is told what it took, or what it did not and why (Coil's
  diagnostic, a paused function), as a problem to act on. A session is told at
  its start that the project is a running program and how to work on it. A
  turn does not end while the program lacks what its files say, or runs
  drift.

`claude-plugin/` is a Claude Code plugin with those three hooks and a skill
(`skills/live-coil`) that says how to work on a running program. It needs
`live` on the `PATH`.

### Live in development only

A program that imports `live` is live in every build. To be live only while
you develop it, import `live.api` instead and make the live build a profile:

```toml
[dependencies]
live = { path = "path/to/live-coil-2" }

[profile.live]
inherits = "debug"
use = ["live", "live.nrepl", "live.check"]
```

```coil
(module app)
(import "live.api" :as live)

(defn* main [] (-> i64)
  (loop
    (live/steady (frame))       ; a region, as `live/steady`
    (live/blocking (wait)))     ; as `live/blocking`
  0)
```

```sh
coil build --profile live --emit-state build/live/app.state -o build/live/app
coil build --release        # the program as written
```

The live build serves nREPL from the start of `main` by itself, on the
loopback at `LIVE_NREPL_PORT` or a free port, which it says on standard error
and writes to `.nrepl-port`. Every other build is the program as written:
`live.api`'s `steady`, `blocking` and `around-callbacks` are their bodies
alone, and the program has no compiler, no server and no gates. In the test
program `tests/running/devonly.py` builds, that is 55 KB against 7.9 MB and a
20 MB state. A program that starts the server itself (`live/start-nrepl!`,
with `live.nrepl` imported) is served from there instead; a second start
answers the port the first bound.

### Changing a struct or a sum

Send the definition again as it is to be. The type is laid out as it is
written, at whatever size that is, and every value of it the program holds is
built again: in a global, in a list, inside another struct, in a fixed array
`(array T N)` (element by element, however deep), inside an `Option` or any
other generic. Every type of the program that names the
changed one is laid out again with it, in whatever module it is. A generic struct or sum is edited the same way,
and each of its instances is built again.

- A field the struct keeps (same name, same type) keeps its value. A global
  whose type is a fixed array of the struct is built again element by element.
- A `live/init`, `live/becomes` or `live/migrate` runs inside the program as
  the edit lands: one that fails (a panic, `fail/fail!`) ends the program, as
  any failure of its own does (Jimmy, 2026-11-28).
- A field the edit adds, or gives another type, takes what the edit says:

      (defstruct Particle [(x i64) (y i64) (hue i64) (visible Visibility)])
      (live/init Particle hue 20)
      (live/init Particle visible (if (.visible old) (Visible) (Hidden)))

  `old` is the object as it was. A field with a default,
  `(hue i64 :default 20)`, needs no `live/init`: each object takes the default,
  as a construction that does not name the field does, and the constructions
  the program already has still compile. An edit that says neither is
  rejected: live does not invent a value.
- A sum goes by its variants' names: a variant that is written as it was is
  that variant still, wherever it is now in the sum. Its fields go by their
  names, as a struct's do (Jimmy, 2026-11-29): one whose fields are in
  another order, or that drops one, keeps each field it still has, of the
  same type, and what that field holds (pointers in it are found and placed as
  in a struct's). A function the edit does not send that uses such a
  variant, as the compiler says, is paused, saying why: a variant, unlike a
  struct, is matched and built by position, and compiled again as written it
  would take the fields in their new order (research round 20). One the edit
  removes, or whose fields it adds to or gives
  another type, takes `(live/becomes Shape Square (Box :w side :h side))`,
  which reads the old variant's fields by name; a `live/becomes` for a
  variant that needs none is what it says.
- A function that uses the type is compiled again against it, or paused when
  it no longer typechecks (a constructor that does not name a new field, a
  match that does not cover a new variant). Impls and derives are declared
  again.
- A global that depends on the type is defined again from its source, and
  what its cell held is carried into the new one. Defining any global again is
  an edit like any other: a cell (`var-static`, `alloc-static`) keeps its
  value, and a constant is what its source says now.
- A global may be its storage itself, `(def g (primitive/alloc-static T))`, and
  is carried as a `Var` is (`static-global?`; round 75, c9rg5q8gvc7). Static
  storage in a field of a global's value, `(def s (S :c (primitive/alloc-static
  T)))`, is found in the checked program with the fields that lead to it
  (`statics-of!`) and carried to the same field of the new value. An array or a
  variant has no such path: an edit that lays out anew what is in its storage is
  refused, unless it says how. So is one that also writes the global another way
  when a macro asks for the storage, as nothing says then which is which. Without
  a type laid out anew, that storage starts anew, and the reply says `(reset g "…")`.
- Storage a function owns, `(primitive/alloc-static T)` with or without what it
  starts with, written in the body of a function or a method or by a macro it
  calls (`coil.var/var-static` is one), is a definition of the module's under a
  name of live's, which no edit to the function defines again: each definition
  of the function is compiled under a name of its own, and would own storage of
  its own, as it starts. It is found in the checked program, once macros are
  expanded (`stored`; research round 64). A function's that is not generic is a
  global (`counter--static-n`), and is built again with its type as any global
  is. A generic's is each instance's: an accessor (`slot--static1-n`), whose
  static storage Coil keeps for each instance. Live does not build that again: an
  edit that lays out anew what it holds is refused, unless it says how (Jimmy,
  2026-11-28). What it holds is its type, and an instance's argument where its
  type names it, so `(slot [P])`, `(slot [(array P 3)])` and a generic that keeps
  a `(Box T)` at `P` are refused, and one that keeps a count for each `T` is not.
  An edit that says none is read again starts it anew.
  When the function is defined again, its storage is told by the name it is bound
  to with `let` and its type (`matched!`); bound to another name or to none, by
  its place among as many of its type. Where live cannot tell, or the type is
  another, it starts anew, and the reply says `(reset f "…")`. Where it has what
  storage of another name had, or what it had before an earlier edit took it out,
  the reply says `(carried f "…")` (research round 65): nothing tells a name that
  is another from other storage that came as the first went. What it starts with
  is read once: another value there is no edit to what it holds. A generic's for a type it
  had none of starts with what the function says now (`starts-again!`; research round 70). An initializer
  that no longer is of the type pauses the function, and what the storage held is
  carried all the same. Storage a definition no longer asks for is kept, for when
  it is put back.
- A call passes and is answered values through a stub, which is of their layout.
  Once every type is laid out (`restub-rest!`; research round 64), each function
  whose signature names one of them is given its stub again, the ones the edit
  defines again itself with the others, and so is each impl of a method that is
  passed or answers a value of one, whatever type the impl is of; what calls one
  is compiled again. A method an edit sends as the program has it, with an impl of
  which another changed, is compiled again by what the edit changes besides
  (`sent-as-it-is?`).
- A value that owns something (its type has `Drop`) is the program's to drop: live
  borrows a global, by `(ref Self)` in `live.rt/Root`, and moves what it holds as
  bytes, so an edit drops none (research round 67). At the prompt a global, a field of
  one (`(.d held)`), and what a pointer points at are lent to what prints them
  (`lending`); any other expression owns its value, which is dropped once it is shown.
- What live keeps of a generic for each instance, its cell's accessor and those of
  the storage it owns, is bounded as the generic is. An edit to a trait declares
  those bounded by it again, of the same name, for which Coil keeps each instance's
  storage (`rebound!`; research round 66).
- A trait whose methods name the type in their signatures is of it as it was: what
  they are passed and answer, and the table of them an object has. Such a trait is
  sent again with the type, as it is written (`with-traits-again`; research round
  69), and is declared again with its impls and its objects as a changed one is.
- What is computed at compile time with a live function would run the function's code
  as it was on values as they are, until the edit has landed (research round 69). A
  constant so computed keeps its value until then, and is computed in the submission
  that follows (`live/const-again`); a function with such a `comptime` in it is left
  for later, unchecked by the edit; one the edit sends itself is refused, and a sync
  sends it in an edit of its own once the rest has landed (`after-types`). A constant
  so computed that has the type in it refuses the edit: it can neither keep its value
  nor have another yet.
- A trait object that may be of a changed type is made again, and the object
  it points at built again as its type is now: where the edit has put it,
  when it is a global's cell, and otherwise in memory of its own from
  `malloc`. Two trait objects of one object are of one object still. The
  memory the object had is left as it is: nothing says who owns it (Jimmy,
  2026-11-28: it stays so, and what points at the object is made to point
  where it is now).
- A trait object's object may be within a value the edit builds again, as a field or an
  element is: the object then points where that is now, whether or not the edit changes a
  type the trait is for (`live.rt/redyn-point!`; round 75, c9rg5qm23sk). So each trait the
  program defines has its objects' impls of `Reshape` and `Repoint` from the start: what is
  compiled with an object of it, as a global's walk is, asks them. What such an object holds
  is looked into only when the edit lays out anew a type the trait is for.

#### Pointers

An edit that builds values again moves them: a global's new cell, a list's
new storage, a trait object's object. Every pointer the program holds where
live can see it by its type, in any global and in whatever a global holds by
value (fields, fixed arrays, lists, maps' values, options, `coil.var`'s
`Var`, `coil.fixedlist`'s `FixedList`, the program's own generics and sums, a
trait object's object), points afterwards at the same part of the value where
it is now: a pointer to a whole struct at the struct, one to a field (`(ptr
i64)` to `.y`, `(ptr Inner)` to a struct inside it) at that field, a slice at
the same elements, and one past the end of a value (the end of an array, as C
writes it) past its end (Jimmy, 2026-11-28, rulings 1 and 8). Where a pointer
points is told by its type as well as its address: one past the end of a
value is where the next begins, and is placed as the value of its type that
is there. One past a list's storage is not placed past its end: an allocator may
have put another value of the type there, the program's own, and nothing tells
the two apart, so it is judged as a pointer to such a value (ruling 2; research
round 64).
Each struct and sum of the program has an impl of `live.rt/Repoint` that
visits its pointers, and each module that has globals a function that visits
theirs (`live--walk`); an edit that moves values walks them twice: before
anything is built again, a survey that reads every value as it was, then,
once all is built, the walk that rewrites. The edit's reply says
`(repointed app.alias)` for each global a pointer of which it made point
elsewhere. The storage values had is given back once the rewrite is done.

The survey refuses the edit, with nothing written, as `needs-migration`, when
a pointer it finds cannot be placed (ruling 2):

- one to a value of a type the edit lays out anew, in memory live does not
  build again: the program's own, from `malloc`, an arena or `alloc/create`.
  Read afterwards it would be read with the layout it no longer has. The edit
  says how with a `(live/migrate BODY…)`, code of the edit that runs once as
  it lands and builds such values again, or says no such value is read again,
  `(live/unreached TYPE)`, and lands;
- one to a part of a value the edit takes away or gives another type;
- one into a trait object's object other than to the whole of it: the object
  is built again by its trait's method, after the survey;
- a map's key that points into what the edit moves: a map finds a key by its
  hash;
- a library's generic that keeps values of a type the edit lays out anew
  behind a pointer of its own (`Rc`, `Arc`, `PVec`, `PMap` …), when the
  program holds one that keeps any: live does not build that memory again.
  A pointer into a map's values is placed, as each entry is built again where
  it was.

- a function value whose function returns a type the edit lays out anew, or
  takes one by value as C does (`(fnptr (cc/C) [P] …)`): the code it points at
  is compiled for the values as they were (research round 58). A struct a
  function's parameter is declared as is passed by reference, so its function
  value's type says `(ref P)`, and goes on working, as one that takes or
  returns a pointer does. A `live/migrate` that uses the global the value is in
  gives it the function as it is: `(primitive/store! (.cell held)
  (primitive/fnptr-of f))`, which runs once the edit's functions are in place.

A `live/migrate` answers only for the first and the last; for the others the
pointer is pointed elsewhere first (an expression can), or the map's entry
taken out.

A map whose keys are of a type the edit lays out anew is not built again:
its entries are where their hash, of bytes they no longer have, says. One
that holds any refuses the edit unless the edit says none is read again
(`live/unreached`), or has a `live/migrate` that uses the global the map is
in, itself or through what it calls, as the compiler says (`code-decl` in the
migration, `coil.meta/dependents` up from the global, and a function the same
edit defines as it is checked). A migration that does not use it would leave
the map as it was, its lookups missing (Jimmy, 2026-11-29, after research
round 14).

One that uses it may still not build the map again: it reads it only, builds
it in a branch it does not take, or writes another field of the struct the map
is in. So such a map is looked at again once the migrations have run (Jimmy,
2026-11-29, research round 19): its keys' bytes as the rewrite found them are
kept, and each entry still keyed by those bytes, which the edit lays out as
other bytes, is one a lookup does not find. The reply then has
`(stale-keys app.m N)`, and standard error says so; the edit has landed.

A map behind a pointer, in the program's own memory, whose keys the edit lays
out anew is judged as one the walk reaches (`live.rt/keyed-behind!`), behind
one pointer or two (research rounds 22 and 23): one that holds entries refuses
the edit unless a migration that uses its global or `live/unreached` says
how. After the migrations, every such map the pointers then point at, and
every one the walk reaches, is looked at once, against the keys of every map
of its type the rewrite found: a migration may move one map's entries into
another's place.

An empty map whose keys the edit lays out anew is made one of its keys as they
are (`live.rt/empty-map-again!`; research round 64), before anything is built
again or a migration puts into it. The room it kept for entries is given back, as
an entry takes other room now. Its key operations are told how large a key is,
where they said how large one was: `coil.hashmap`'s own hash and compare that many
of a key's bytes, and with the size it had would take different keys for one.

What live cannot see by type it does not find, and the edit lands (Jimmy,
2026-11-28): a pointer in bytes (a `(ptr u8)` buffer, an integer, a cast), of
which an edit that lays out anew a struct some pointer cast of the program
converts to or from says `(cast-reaches app.Inner)` (`coil.meta/cast-structs`)
and lands, as does one whose values a function takes or answers when a definition of
the program casts that function's address, or to its type (research round 73:
`cast` in a record of `coil.meta/dependents`, `cast-by-program?`; live's own casts,
of each function's address into its cell, are left out by who owns them, and a
record that says `cast` alone is no use of the type, `dependents-of`);
a pointer of a type the edit does not change kept in the program's
own memory behind another pointer (live does not follow a pointer into memory
it did not build: one the program still holds to freed memory would fault the
walk); the pointers inside a library's types other than those above (a
library generic whose fields name the library's own types is not walked into
by live, and a pointer into one of its values is refused); what a
generic of the program's own that says how its values are built (below)
keeps behind its pointer.

What an edit cannot reach, it does not build again:

- a value the program reaches only through a raw pointer, which the survey
  above refuses the edit for, unless the edit says how;
- what a generic keeps behind a pointer of its own. An instance that holds
  the changed type in its fields is built again field by field, or variant by
  variant; a list and a map build their storage again. A generic of the
  program's own that keeps a type parameter behind a pointer says how in an
  impl for all its instances, `(impl [(T live.rt/Reshape)] live.rt/Reshape
  (Mine T) …)`, as `live.rt` does for `ArrayList`. Without one the edit's
  reply names each instance the program has made,
  `(not-rebuilt "Mine" [app.Point])`, as it does a map whose keys change;
- a value in a local of a function that is mid-flight when the edit lands.
  `(live/steady BODY…)` marks what must see one version of the program, a
  frame or a request: no edit lands while BODY runs.

A type or a global of another module that holds a changed type is laid out
or defined again with it, in its own module, however that module names the
type (`shapes/Point`, a `:use`d `Point`, `shapes.Point`). One that reaches the
type through a name live does not follow, as an alias, is refused as
`not-implemented`.

An edit whose code that runs as it lands calls a paused function, directly or
through what it calls, is refused, naming the way to it (Jimmy, 2026-11-28):
the call would wait for the function's redefinition with the program held. A
migration (`live/migrate`) runs once the edit's functions are in their cells,
so redefining the function in the same edit is enough; a `live/init` or
`live/becomes` builds values before they are, so the function is redefined
first, in an edit of its own.

An edit to a type checks every function that uses it, and compiles at most
sixteen of them itself (`(live/eager N)` in the edit says another number); it
reports the rest as `(deferred f)`, and each of those is compiled when it is
first called, or when the nREPL server's own thread gets to it, a module's
together. One that no longer typechecks is paused by the edit, and the edit's
reply says so, as for any other (A1; Jimmy, 2026-11-28). A program that does
not serve edits compiles everything in the edit.

What is left is kept by its key, as the entries have it (`f`, `m of Type`), not by
its source, and what is compiled is what the program has by that key then
(`(live/deferred KEY)`; research round 66): an edit that defines it again or deletes
it meanwhile is not undone, and a method is compiled as a method. The queue is taken
from with the session held only, so whoever has the session has in it all that is
left. Two callers cannot wait for the compiler: an edit that runs the program's code
as it lands (`live/init`, `live/becomes`, an impl of `live.rt/Reshape` of the
program's own), and code run at compile time. Each has the queue compiled first
(`compile-first?`, `compile-all-left!`), and is sent again. What makes trait objects
again is never left. One that cannot be compiled when it is called is waited for, as
a paused function is.

A thread that calls one waits for the compiler in the middle of its region, at a call
nobody who wrote it knows to wait. It lets go of its region, as the compiler has to put the
function in its cell, and only what is compiled so lands meanwhile (`quiet?`,
`lands-left!`; research round 70): its region goes on with the program as it was, and an
edit waits for it to end, as for any region.

An expression is compiled for the program as it is, and has its turn from then
(`expression-next!`): no edit lands before it has begun, nor does an expression compiled
after it begin. An edit that has waited for the program and finds one when it has the
session gives way to it (`give-way!`). So a call is answered as of when it was sent, not by
what its connection sent after it, and never runs code compiled for values as they had
been (research round 70).

### Changing a trait

Send the trait again as it is to be. It is declared again, and with it every
impl the program has of it, in whatever module each is.

- A method the trait loses goes from each impl; what called it is paused.
- A method the trait gains, or one whose signature changes, needs each impl to
  have it: the edit sends those impls too, in their own modules
  (`(module shapes) (deftrait …) (impl …) (module app) (impl …)`). An edit that
  leaves an impl without a method the trait has is rejected and names the impl.
- A function that uses the trait, in a bound or through a trait object, is
  compiled again, or paused.
- A trait object the program holds, `(dyn Trait)`, in a global, a struct, a
  list or any other generic, is made again: it is the object it was, of the
  trait as it is now. `live` gives each trait of one parameter a first method
  of its own for this, which each impl gets with it.

Deleting a trait (`(live/delete Trait)`) is refused as `not-implemented`.

### Threads

A thread runs the program inside a region, the body of `(live/steady BODY…)`.
Regions of different threads run at once. An edit lands only when no thread is
inside one, and has the program to itself while it does (`live.rt`, "the
gate"). An edit that arrives while a thread is inside a region is not refused:
it waits, and lands the moment the last region ends.

How an edit waits. Its submission is compiled with the program running, and
its entry asks for the program. A frame ends within the quarter of a second
the entry waits, and the edit lands. When it does not, the entry writes
nothing and rejects its own submission, and the server waits for the program
with the session free (`live.nrepl/compile-edit!`): expressions sent meanwhile
are answered, and one of them can be what lets a stuck thread go. After a
second of waiting the client is told what the edit waits for, as an nREPL
`err` message, and again every five seconds. When the program can be had the
server keeps it and submits the edit again, so the program's threads are
stopped for that second compile. Edits land in the order they were sent.

What the program has to do for that to be sound:

- Everything a thread runs of the program, it runs inside a region. The
  function that holds a thread's loop is a `defn*` whose body is little more
  than the region: a function that never returns cannot be edited anyway
  (`game/src/game/play.coil`, `run`). What it calls between two regions is a
  `defn*` too (`game/src/game/canvas.coil`, `rest`).
- Nothing an edit can change is carried from one region to the next. What the
  program holds is in its globals, which an edit builds again; a local of the
  loop's function is not. A `defn*` of the program that binds a local of a live
  type (one that names a struct or sum of the program, by value or behind a
  pointer) outside a region and reads it inside one is warned of as it is
  built: `live: `p` holds a app.Point from outside this region (live/steady)…`.
- A callback is a region. `(live/around-callbacks SETTER)` makes every
  callback of a framework that brackets its callbacks one: Veneer's
  `around-callbacks!` takes what to run as a callback begins and ends, and the
  game's handlers are plain live functions (`game/src/game/main.coil`). A
  callback that reaches the program any other way enters by a `defn*` that
  holds a `live/steady`.
- A thread's entry or a callback (a `defn*` with a calling convention of its
  own) calls live functions only inside a region. One it calls outside every
  region, directly, inside `live/blocking`, or through a `defn*` of the
  program's that it calls between regions, is warned of as the program is
  built and by `coil check`: `live: `app.step` is live, and `work` (a
  thread's entry or a callback…) calls it outside every region`. A live
  method counts as a live function (`app.Point::bump`), and so does a trait's
  method called through a trait object (`app.Steps::go`). Edits still land (Jimmy, 2026-11-29).
- A thread does not block for long inside a region. `(live/blocking BODY…)`
  leaves the region for BODY, a call that calls nothing of the program's.
  Blocking between two regions costs nothing and holds nothing up.

What an edit does about a thread in `live/blocking`. One that only redefines
functions lands. One that lays values out anew (it changes a type, or defines
a global again) lands too, unless the thread is inside a function the edit
compiles again, which holds values as they were laid out; then it waits for
the thread to come back and end its region, and says which function. The
thread records where each function it is inside returns to as it leaves
(`backtrace`); the edit's entry says what the edit replaces (the code each
cell it writes held, the `defn*`s that depend on a changed type, and the
changed types, which the symbol of a generic's instance or a type's method
names); and the server names the function each address is in, by the
operating system for code the program was built with and by the session for
code edits added (`coil.jit/jit-symbol-at`). A function that cannot be named
counts as one the edit replaces, so on a system whose `dladdr` does not name a
program's own functions every such edit waits.

A `defn*`, or a function with a calling convention of its own, is compiled
once and for all (Jimmy, 2026-11-29). It is where the program meets what is
not live: `main`, a thread's entry (`Thread::spawn` takes a `:cc (cc/C)`
function), a callback. live never defines one again, so its code is never
retired and nothing is left running code that is gone:

- An edit that changes what one uses (a type it lays out anew, a constant
  defined again, a global given a new cell) is refused, `not-implemented`:
  `live: `app.run` is a defn* … and it uses `app.Point`, which this edit
  changes`. The compiler says what uses what (`coil.meta/dependents`). Move
  what it does with that into a `defn` it calls: a loop whose body only calls
  live functions in its regions uses nothing an edit changes.
- An edit that defines one the program has again is refused in live's words,
  and sent again as it is, it is left out: what runs it goes on in the one it
  has, until the program starts again. `sync` says `(restart FILE LINE
  NAME)` of one changed in a file, and sends nothing.
- One that calls a function given other types, or deleted, is not refused: it
  goes on calling the function as it was, as a function value saved before
  does (coexist §18.3), until the name is defined with those types again
  ("Versions a name had").

A `live/init` or `live/becomes` reads `old`, the value being carried, and
may read a global the edit leaves as it is. One that reads a global the edit
builds again is refused: until that global's own values are carried into
its new cell, the cell holds what its initializer says, in an order the
edit's forms set (research rounds 8 and 10). Two for one member in one edit,
as two migration files would give, are refused, at both: which was meant is
not live's to choose, and a sync holds both files. The compiler says what each node of the code that builds
values again names (`refuse-rebuilt-reads!`).

A global whose type an edit changes, `(def g (var-static i64 5))` sent again
as `(def g (var-static f64 9.5))`, cannot keep what its cell held, which is of
the type it had: it holds what its new definition says, and the reply says
`(reset g "its type changed")` (research round 32). Its type is the checker's
for its value, `(mut (coil.var.Var i64))`, kept with the global's record. One
whose type stays keeps what it held, a struct the edit lays out anew
included.

What a file writes twice (research round 38). A module's inherent impls of
one header are merged into one before lowering (`with-impls-merged`): Coil
retires them together, and live keys their methods by the header. Before
this, the build lost the methods of all but the last impl, and a save that
changed one deleted the others' methods. A method of such an impl that an
edit sends unchanged is left alone, unless it is paused. In a session, a
name defined twice in a module, an impl of one trait for one type written
twice, or a method written twice in a type's inherent impls is refused at
the second (`defined-once!`). Sync sends a form together with the file's
other inherent impls of its type. It does not send a copy the program
lacks of a name the file defines twice, of a trait impl it writes twice, or
of a type whose inherent impls write a method twice. What counts is which
copy the program has, not which comes first in the file (research round 39).
Each held copy is `(pending FILE LINE KEY "…written twice in this file…")`,
and the program keeps what it has. A method defined again after an edit
deleted it lets what was paused for want of it go on (`readers-again!`).

A new `defn*`, or any definition live leaves as written, is reported
`(defined NAME)` by live itself; sync no longer adds its own record.
What the compiler warns of in an edit that lands, a macro's `primitive/warn` or a lint's,
is in its reply as `(warning TEXT)`, with its place, and in a save's report. An
expression's are sent before its value, as what it wrote to standard error. Only what is
in the code that was sent counts: an edit compiles others of the program's functions
again, and their warnings were said before (`live.nrepl/kept-warnings`,
`tests/running/said_warnings.py`, round 74). live's own warning that a thread's entry calls live
code outside every region (`say-outside!`) is such a record too. In a
session, the live functions it checks for are the state's entries, because
an edit's modules do not carry `live--live`. The `live` CLI shows a warning
record as a note (research round 38b).

What Coil builds, live builds, and it runs as it does plainly (research round
72; `tests/running/as_coil_builds.py`). What a program may write in more than
one way is lowered in one, before anything else (`plain-forms`): an impl of an
alias of a trait, a method with `:inline`, what follows a struct's fields. Some
functions live leaves as they are written, as it does a `defn*`, since a pointer
cannot call them and live calls a function through its cell: one with a
parameter pack, a method with a `:cc`, and one given to
C (`export-c`) with a struct or a sum by value, which C passes another way than
Coil. An edit to one is refused, and says so. What live does not do: tell a trait
and a type of one name apart (it refuses a module with both), and, with a
compiler older than the one after db86d380, run a tail recursion to any depth. A
module that registers a checker or a transform is the program's as any other is.
A module may declare an extern twice, as it is. A function with an `(out T)`
parameter is live from round 75: its stub passes the place on as `(out NAME)`, which
says to a call through a pointer that the place is filled, as nothing of the pointer's
type does (factory-bugs c8mulqjj987). A lint that goes through
`coil.meta/user-forms` sees the program's functions in a live build and in an edit: an
implementation is made like its author's form (`implementation-of`), which a compiler
from 3ba907583 on counts as the author's (`bugs/author_of_rewritten`). With an older one
such a lint sees neither. What does not build with `--emit-state` does not build
live (`bugs/state_macro_trait`).

Storage a function owns that starts with a function's address is a global as any
other is, and what it holds is looked at as a global's is. Only an address cast to
another type cannot be in a global's definition: that storage is an accessor's, as a
generic's is, which live does not walk or build again, so an edit that lays out anew
its type, or one that it has a pointer to, is refused unless it says how
(`starts-with-code?`, `tests/running/code_storage.py`). So is one that lays out anew a
type the function at that address takes or answers by value, though the storage has
nothing of it: called through the address, the function is as it was (`casts?`, round 74,
c9ehps5z8x4). What calls it casts the address back first, and names the type to do so;
where nothing of the program does, the edit lands and it is said (`cast-back?`). An
address put there later is behind a cast, and is said too (`cast-reaches`). A function
that is given a pointer to the type, or a value that owns nothing, reads it itself, and
counts as none of these.

What live keeps of a map's keys while an edit lands is their bytes, and never a key: one
that has `Drop` is the program's alone (`live.rt/keys-snapshot`, round 74, c9fl5ecabu7).

A thread that holds a pointer into what an edit lays out anew is found by the
frames of its stack, and those by the names of implementations (`touched?`). A stub
calls its implementation in tail position, and has no frame of its own with a
compiler newer than 24bfd16b.

Sync treats an `extern` as bound, like a `defn*` (research round 38c): a
changed one is a `(restart …)` and is not sent, and one the file no longer
has is `(kept …)`. Before this, a changed extern was rejected with every save
until a restart, and a removed one was a permanent `pending-delete`.

`(live/delete NAME)` deletes a global or a constant too, as a sync sends it
when the file no longer has one (research round 34): the name goes, and a
function that reads it is paused. A deleted global's cell is no longer
walked. A type, global, constant or declaration made from it refuses the
delete, unless the same edit defines that again or deletes it. Sync reports
a delete that did not land as `(pending-delete FILE NAME WHY)`, and the
`live` CLI counts it as a problem. What an edit deleted is remembered in the
state (slot 4). When it is defined again, the program's paused functions are
compiled again, and those that now typecheck go on. A global defined again
gets the storage it had (Coil keeps a name's `alloc-static` storage), so its
cell is overwritten with its new definition's value, made in a
`NAME--afreshN` def. A definition that an eval deletes and a file still has
is forgotten by the file's tracker, so the next sync sends it again.

An edit whose globals defined again each change type, and that changes no
type, lays nothing out anew: each such global gets a cell of its own and the
one it had stays as it was. It does not wait for threads parked on paused
functions or held in regions (research round 33). The note an edit that does
wait gives says a fix that lands ahead of it is written for the program as it
is now, before the waiting edit.

A constant given another value takes with it, by an eval as by a sync, each constant
computed from it, as it is written or in what its compile-time code calls, however far
(`constant-changed!`; research round 70): with the edit when nothing live runs to compute
it, and otherwise once the edit has landed. One that a type, a global or a signature was
made from, however far from the constant sent, refuses the edit. A live function or method
with a `comptime` in its own code holds what that came to, and is compiled again as a
constant is computed again (`functions-again!`). What an edit sends beside other changes
is compiled with the functions the program has: the submission that follows looks at what
it came to be computed from, which only the compiler can say, and then, and computes it
again when that is something the edit changed (`after-landing!`). Each is computed after
what it is computed from, and once: one that waits for another of the same or another
module (`live/consts-waiting`) goes in the submission after (`lower-consts-again!`). Two
computed from each other, which an edit can make and no build has, are each computed from
the other as it was. What is computed from a definition is looked for from both ends in
turn, its callers and what anything computed depends on (`look-further!`), so an edit to
what a whole program calls does not look at the program.

A constant computed from a type, `(sizeof T)`, is defined again with it, and
what reads it is compiled again; so is one computed by a function that uses the type. A
constant computed at compile time by calling a live
function, `(const S (comptime (fsum 6)))`, keeps its value when the function
alone is defined again by an eval ("Keeps old value"). Sent again with it, unchanged as
it is, it is computed again (research round 26): the compiler has it depend
on the function its `comptime` is hoisted into, which calls `fsum`, and it is
computed in a submission that follows the edit, `(live/const-again S)`, once
`fsum`'s cell holds what the edit gave it (`live.rt/again-source`); the
reply's report goes on from the edit's. One that kept its value is marked so: sent again
in a later edit, unchanged, it is computed again then, once (research round
27). What it depends on is followed up through every function that calls the
redefined one, however far, and a constant computed again has the constants
that read it computed again with it (research round 28). One a type was made
from, a struct whose array it sizes, keeps its value: the reply says
`(kept N "`app.Buf` was made from the value it has")` (research round 29).
So does one a global reads, its type or its value, or a function's signature
(an array parameter sized by it): sent with another value, such a constant is
refused, as a struct's is (research round 30). A sync is different: the
files are what the program is to be, so a sync that defines a function again
computes again, after its edit lands, each constant whose compile-time code
reaches the function, as if sent with it, and compiles again what reads it
(each module of a sync's submission says `(live/files-say)`). Until round 41
a sync left such a constant with the value the old function gave it, and the
next sync said `()`: the program silently differed from its files
(live-coil-2-bugs c52gy0qn248). A sync's edits are followed by
`live/const-again` as an eval's are. A constant new to the program, in an
edit (sync or eval) that defines again a function it names, or one that calls
it, is computed again once the edit lands: its `comptime` ran with the cell
as it was, and it has no value of its own to keep. The first time it runs the
functions the program has, as a call of a live function is a load of its cell
and nothing more: when the edit mends a function that panics or never ends, and
the constant calls it, the eval is refused, or runs on until it is interrupted,
and a note names the functions the edit defines again and says to send them
first (research round 71). Which constants of an edit are computed from what it
defines again is looked at once it has landed, by a submission that computes
nothing (`live/const-look`), which an interrupt finds nothing in to stop. Each submission that follows an edit waits for the
program as the edit did (`follow-edit!`): when a thread stays inside its region,
or waits there for the compiler to make a function left for later, the request
takes the edits' turn and waits with the compiler free. What it was to compute
is put back in the queue meanwhile, so what others land is computed with it.
Until round 71 such a constant was given up, with the value it had, in any
program whose region lasts longer than 250 ms. A `comptime` that panics fails its submission
with Coil's compile error (Coil f9fbd08d): a constant sent again with a
function whose code panics at compile time is not computed again, the reply
says `(not-computed-again "…")`, and it stays marked, to be computed when it
is sent again. Compile time is never limited: no quota, step count or
timeout is put on a `comptime` or a macro, and only a cancel its client asks
for stops one (Jimmy, 2026-11-30: "get rid of anything that limits compile
time. We will always allow full compile time execution"). A computation
that never ends is stopped by an `interrupt` (below): Coil polls a cancel
word at each loop turn and function entry of code it runs at compile time,
and a submission whose ticket is cancelled (`jit-cancel!`) fails with a
located diagnostic. One computed again after its edit landed keeps its value
and is marked, as one that panics is (`(not-computed-again "…")`). A constant that sizes a struct's array is
not changed under it (refused, `not-implemented`).

A closure is live (Jimmy, 2026-11-29). live writes
`(defclosure NAME [CAPTURE…] [PARAMETER…] RETURN BODY…)` itself, in place of
what `coil.closure` would write, with the same definitions: `NAME-env` its
captures, `NAME` its object (its `code` and its `env`), `NAME-new`,
`NAME-call`, `NAME-set-code!`, `NAME-free` and `Callable` for `(ptr NAME)`,
each live; its body is the live function `NAME--live-body` of its captures
and parameters, which `NAME--live-call` calls with what the environment
holds. The object's code is `NAME--code`, a `defn*` that `NAME-call` calls
through and that calls `NAME--live-call` (`live-closures`). A record of the
closure, `(live/closure NAME CAPTURES PARAMETERS RETURN)`, is kept with the
program's forms and compiles to nothing.

An edit of the body redefines it, and a closure made before runs the new
body: `(redefined NAME--live-body)`. The `defclosure` sent again as it is is
written as its body alone; one given other captures, parameters or another
return is refused, as the closure's values are laid out by them: the form's
own mistake, so a sync leaves it out and lands the rest of the save.

An edit to a type the closure's captures, parameters or return hold lays its
environment and object out anew and compiles its functions again. Its code is
compiled again in place of the one it was. `NAME-new` says each object it
makes, and `NAME-free` each it gives back (`live.rt/closure-made!`), and the
edit goes through every object of the closure, whatever holds it, a global,
a map, or only a thread's local (`NAME--again-S`, `live.rt/closures-again!`):
each stays where it is, its environment, which only the object points at, is
built again once in memory of the size it takes now, the memory it had given
back, and the object is pointed at it and at the code as it is now. What an
environment holds is surveyed and walked as a global's value is. A pointer to
an object a thread keeps between regions is not warned of as carried. The
registry keeps what each object's two fields held when live last wrote them:
one given back other than by `NAME-free` (an `alloc/destroy` of it), whose
memory holds something else now, is left out and forgotten (research round
22). Its memory is read to tell, so give closures back with `NAME-free`.
The edit's pass over a closure's objects holds the closures' lock, so a thread
outside every region that makes or gives back an object waits for it, and no
object is given back under it (research round 23). Two things refuse such an edit, `not-implemented`, as the code
they hold or give is compiled once for the types as they were: a function of
the program's that reads an object's `code` itself, when the edit lays out
anew a type the closure's parameters or return hold (the compiler's
dependents of the field, and its dependencies of `NAME--code`); and one that
calls `NAME-set-code!`. A closure is made by a live function, so making one
outside a region is warned of as any live call there is.

A closure's call (`NAME-call`) runs its body, for the outside-region
warning; taking a function's address is not a call of it. Each capture and
parameter is `(name type)`; a closure that binds one by a pattern is compiled
by `coil.closure` as written, and is not live.

A macro, or a function macros call (a `defn` that takes or returns Code), is
not given again: what uses it is expanded already, and Coil gives no static
definition another body under its name. The edit is refused saying so.

A module that imports `live` has each of its functions said, once, on standard
error, when it runs on a thread that is outside every region and does not
have the program to itself (an edit, an expression): `live: NAME ran outside
a region`. The check is the calling thread's own, whatever other threads do:
a load of the gate and of the thread's place at it (`pthread_getspecific`),
in the function's stub, about a nanosecond a call in a release build. A
library the program uses, which does not import `live`, is live and edited
like any other module, and is not checked.

An expression sent over nREPL runs with the program to itself, as an edit
lands: it and a thread's region never run at once, so it may change what a
frame reads. One that blocks wraps the wait in `live/blocking`.

A thread parked on a paused function has left its region, inside the
functions that called it, as a thread in a blocking call is, and records
where it is the same way (Jimmy, 2026-11-28, rulings 3, 5 and 6). An edit
that lays out anew what those functions hold:

- when it defines the paused function again itself, lands that definition
  first, alone, against the program as it is; the thread goes on, runs out of
  its region with the values as it had them, and then the rest of the edit
  lands. When that definition does not compile alone (it needs the change),
  the edit is refused as `old-code-in-use`, naming the thread's function, with
  Coil's diagnostic: the function is sent on its own first;
- otherwise waits for the thread, as for one in a blocking call, and says it
  waits on the paused function. Meanwhile an edit another client sends that
  only defines paused functions again lands ahead of it, though the waiting
  edit holds the edits' turn (the server tries it with the entry
  `(live/commit-fix)`, which refuses anything else; that edit then waits for
  its turn).

A function holds what an edit lays out anew when it depends on it, as the
compiler says (`coil.meta/dependents` of each type laid out anew, and of each
global given a new cell), or calls a function whose signature names such a type:
it may have the value from that one and never name its type (`note-holder!`,
`live.rt/touched?`). So does what calls a function that depends on it and may
hand out a pointer, as its signature says: it returns anything but a number or a
truth, or is given somewhere to write one. The pointer may be into such a value,
to a field of it (`(ptr i64)`; research round 60). And so does what a holder calls, and
what that calls, when it takes a pointer to something such a value has in it, at any
depth, as `(ptr i64)` is for a struct with an `i64` (`note-given!`, `points-inside?`;
research round 73): a call in tail position leaves no frame of the holder, and what was
called is all a thread shows of it. The compiler says which those are
(`coil.meta/tail-calls`), an owner's drop among them, and they are all the native backend
makes a jump of (`primitive/exact-tail-calls?`, round 74): a thread inside a function that
takes a `(ptr i64)` of its own is waited for only when a holder calls that function in
tail position. LLVM, in a release, makes a jump of any call it finds nothing left to do
after, so in a release such a thread is waited for whenever a holder calls the function.
LLVM can be asked not to (`primitive/exact-tail-calls!`), and live doesn't: functions that
take different things and call each other in turn would run out of stack in a live
release, after 100,000 calls or so, where Coil's own release goes on.
`_` is a call through a pointer: any function whose address the program takes
(`note-addressed!`), or any impl's method of the trait it goes through. Raw
bytes count when the value has a byte in it, and otherwise not: a read buffer would be
taken for a pointer cast from one, and an edit would wait for each thread that reads. A
global's definition again moves what it holds to another cell, and is looked at alike.
A method is told on a stack by its module and name alone, since a thread may be in one an
earlier edit replaced: a thread in another type's method of that name is waited for too.

A global may keep such a pointer, and its type need not say so, as `(ptr i64)` doesn't. What
reads that global then has a copy, which points at the value as it was once the edit has
built it again, though the global itself is repointed. Which globals keep one, only the
edit's survey finds. So the edit's entry says who uses each global that may
(`note-copies!`), and once the survey has found one that does, a thread in a blocking call
inside such a function is waited for: the edit gives the program back and is sent again
(`live.rt/copies-held?`, round 74, c95pqqg6f9r).

Who called what answers such a pointer is followed by name, and through a trait: what calls
a trait's method by a bound or a trait object names no impl, and may have called any
(`note-trait-callers!`, round 75, c9rg5qfnu4z). A generic has no record of the trait that
bounds it, and is told by its bounds. What live leaves as it is, a `defn*` or a `(fn …)`, is
followed as a live function is (`note-fixed-holder!`). So is what calls such a function
through a pointer, as Coil says by the pointer's type (`meta/pointer-callers`,
`note-pointer-callers!`; it needs the install after f7688064f), a library's function that is
given the pointer among them.
A thread in such a caller is waited for whichever function it was given: Coil says who may
call a pointer of a type, and a call site's pointer may be any function of that type whose
address the program takes. So a `coil.iter.fold`, or a function of the program that calls a
pointer it's given, waits when it is given one that holds nothing while elsewhere it is given
one that hands out a pointer into what moves (research round 75, overlib.py). That is a wait
too many, never a lost write. Telling them apart would need what each call passes, in each
instance and context, which is more than the compiler can say, so live doesn't ask it.

In a release a function's body may be in its caller, which is then all a stack shows of it:
what calls a function live leaves as it is, one the edit waits for, is waited for too, unless
it says `:inline (Never)` (`note-inlined!`). One that says nothing is waited for so where the
compiler says that the program's code may be built so (`primitive/bodies-moved?`,
factory-bugs c9tqcrwsesp: LLVM, optimizing; needs coil 174fb864 or newer), and one that says
`:inline (Always)` or `(Hint)` everywhere.
All of it is said before any of the edit is lowered (`note-holders!`), when the state
still has what the compiler's answers name. A `defn*` whose address only another `defn*`
takes is not found, nor is a `(fn …)`, which the compiler has no name for that says whose
it is (`bugs/fn_unnamed`). One the edit compiles again for
another reason holds nothing of it, and is not waited for: a paused function
whose missing callee the edit puts back, or one the edit's forms define again
(research round 59). Before that a save that put back a deleted function, and
added a field to a struct its callers did not use, waited for the thread parked
on the caller, which waited for the save.

An edit that puts back a function an earlier edit deleted is taken as one that
defines a paused function again is: alone it lands ahead of one that waits, and
as part of an edit a parked thread holds up, it lands first, alone
(`gives-back?`), with the paused function when the edit defines that again too:
it may call what is put back (research round 62). When that is not enough, every
function a sync gives another meaning lands first, as an edit of its own that
waits for threads inside their regions (`turns?`): one given the types it had, or
one a `defn*` calls still. A part lands first only when the function is paused no
longer with it (`(live/frees NAME)`), and an edit that lands whole lands no such
part. When nothing of the edit lets the thread go on, it waits, and an interrupt's
answer says whether a part had landed. It is not when a `defn*` still calls the deleted function as it
was ("Versions a name had"): that one would change under a thread's region.

An edit that waits can be stopped (`interrupt`; round 59), by its id, or by none
when the session serves nothing else: it waits no longer, nothing of it lands,
its client is answered `interrupted`, and the edits behind it have their turn. A
sync's client is told what its edit waits for, as an eval's is.

A program may compile in a `coil.jit` session of its own. Coil compiles for one thread
of a process at a time, and refuses another's at once (`jit-busy?`). Live rests a
millisecond and sends the same again, until it is compiled or its client interrupts it
(`live.nrepl/again-when-free?`, `tests/running/busy_compiler.py`; round 74). An edit that
has the program to itself by then gives it back: what the program compiles may wait for a
thread the edit keeps from going on. The program's own compile is refused in the same way
while live's runs, and it has to try again too.

Requests that edit take turns, in the order they came (`Turns`; research round
63). One that waits for its turn is told so after a second, and every five, and
can be interrupted there. One whose client has gone lands when its turn comes, as any
`eval` runs whose client has gone. An `eval` that only defines paused functions again, or
puts back what they lack, is tried ahead of an edit that waits for a thread parked
on one, and looks again as it waits: it may come before that edit has begun to
wait. An edit that waits for the program has the session free, so others are
compiled meanwhile, and stand aside too: how its wait ends is the waiting thread's
own to know (`live.rt/reserve!`), and not the gate's.

An edit that gives a function other types, with a thread parked on it, is refused
as `old-code-in-use` when the thread would be left there: when the version it
waits on is paused still once the edit has landed (`stranding`).

A definition an `eval` gave the program is drift until the program has it from a
file. A file that says the same, in a save that was rejected, does not count: the
file may be put back, and then the two differ with nothing to send.

A paused function waits until it is redefined, and sent again unchanged counts
(SPEC.md A1). An `eval` that undoes what paused one leaves it paused, for its
client to send again. A sync's files say each function as it is, so a save that
undoes what paused one sends it again, and it goes on (research round 60).
Nothing says what a paused function lacks: a pause calls nothing its function
did, so the compiler has no dependent to name. Each is checked again from its
source by every sync that does more than give functions other bodies
(`paused-again!`): one that gives a function other types, or changes a type, a
global or a constant. One that stays paused, and for the same reason, is not said
again, and does not keep a change that lands whole from landing.

A woken thread goes back into its region ahead of an edit that waits, as one
back from a blocking call does.

An expression a client sends that calls a paused function is answered at
once (Jimmy, 2026-11-29): the redefinition is the client's to send, and the
client waits for the expression. The reply is `eval-error` with `ex` `paused`
and `err` saying the function and the record the edit that paused it gave,
`(paused g "why")`. Then the expression's thread waits on the function as a
program thread does (A1), having let go of the program. Once the function is
defined again it goes on inside a region, as a program thread does, not with
the program to itself: what it has left to do, its defers among it, may be
what a thread inside its region waits for. An edit does not land under it,
but it runs alongside the program's threads, and what it writes may race
theirs (research round 22). What it answers is dropped.

nREPL's `interrupt`, with the id of an expression its own connection sent
that runs still, stops it (research rounds 23 and 24): ids are a client's own,
so one of another connection's is a mismatch. It stops at its next call of a
live function, at a turn of a loop of the program's own code, its own or a
function's it calls (every loop is a `loop` once macros are expanded, `for`,
`while`, `while-let` and the rest, and each turn of one begins with a
volatile load of the count `live.rt/stopping-cell` keeps, which calls `live.rt/interrupt-point!`
only while an expression is to be stopped; a `loop` is the form only where an
expression is, not a field, parameter or binding named `loop`), as it waits on a paused function, or, sent while it waits for the
program, before it runs anything. It lets go of what it has of the program and its region, its client
is answered `interrupted`, and its thread ends. Its defers do not run (Coil
does not unwind a thread, as the JVM's `ThreadDeath` does): the reply says
so, as what it locked is locked still, and an edit that waits on a thread
held in its region says which expression was stopped. The load costs a live
build's loops: one the compiler would vectorize runs at about half its speed,
others about as they would (research round 26). A loop in a library's
code, which is not the program's own, and a `live/blocking` call, are not cut
short: they stop once they make a live call, turn a loop of the program's, or
return. An edit that has compiled is not
interrupted: it lands whole, and an interrupt of it once it lands (its
migrations run) is a mismatch.

A request that compiles is interrupted (Jimmy, 2026-11-30). A connection's
requests are served in order by a thread of the connection's own, while its
reader reads on and answers an `interrupt` at once, with none of the
session's locks: what it stops may be what holds them. Each submission the
session compiles is announced with its ticket (`jit-next-ticket`) and the
request it serves, under the lock of the running expressions
(`submitting!`), and an interrupt of that request's id cancels the ticket
(`jit-cancel!`). What the submission runs at compile time, a `comptime`, a
macro, stops at its next loop turn or function entry; nothing of it lands,
and its client is answered `interrupted`, with Coil's diagnostic of where it
stopped. That holds for an eval's edit and expression, and for a sync: its
form is then `(cancelled FILE LINE NAME DIAGNOSTIC)`, not `pending`, and is
not sent again while the file has its text as it is, for it would run on
again (any change to its text sends it again); the rest of the save is sent
without it. When the diagnostic is in no one form of the sync, each form sent
is cancelled, and its record says so (`"with the rest of its sync"` after
the diagnostic): those are sent again once any file of that sync changes,
since a form that was fine is not to wait on its own text (research,
2026-11-30). `live sync --retry` (a sync request with `retry` "1" or "true") sends
every cancelled form again. A cancelled form also goes again when a sync
sends what it depends on: a definition its text names, or the one Coil's
diagnostic says its compile-time code was running in when it was cancelled
(the function a `comptime` ran on, fixed). It goes in an edit of the sync of
its own, once the rest has landed, so that what it runs at compile time is
the function as the sync gives it, not as the program had it (research
round 40). Files held only check what they would send: such a form stays
cancelled until they land. A connection's requests are served in order, and
edits from several connections land in the order they take the edits' turn,
as before; an interrupt that names no id cancels the ticket that compiles
when it is read, never a later one. A request of the connection that waits behind another is
taken out when interrupted, and answered `interrupted` with nothing of it
done. An interrupt that names no id cancels whatever compiles, whoever sent
it (the program's own watcher's sync too: `live interrupt`), and is answered
`session-idle` when nothing compiles. An interrupt that comes while its
request is served but compiles nothing yet, as the session adopts the
program's state for the first request or the request waits its turn, marks
it: each submission it makes is cancelled as it starts, and its client is
answered `interrupted` (an interrupt that names no id marks the request
whose thread holds the session, adopting the state for it or readying what
it submits; research rounds 40 and 44). Once its edit has landed and it has
no more to send, or it is answered, nothing of a request can be stopped: an
interrupt of it is a mismatch, though its migrations may run still (research
round 49).

A form found wrong only once another had been left out may have nothing wrong but that
the other is missing. When nothing lands, its `pending` record says so after its own
diagnostic (`"with others left out"`), and the `live` command gathers those under "with
those left out, the rest of the edit does not compile either". Each keeps its diagnostic,
as it may be a mistake of its own. Compilers after 3d147d07 give a place to diagnostics
that had none, which is when such a form is blamed at all (round 73).

What an interrupt is answered is true, whenever it comes (research round 50;
tests/running/interrupt_truth.py). A compile asked to stop may end all the same,
when nothing it runs at compile time looks. An edit looks as it takes the
program, under the gate's lock (`live.rt/publish-allowed!`): an interrupt before
that lands nothing of it, and one after is a mismatch, as it lands. An
expression interrupted as it compiled, or before its thread began, runs nothing.
One whose interrupt comes as it ends is answered `interrupted`, saying that it
ran to its end and what it answered.

A sync's form an interrupt stopped is `(cancelled …)`. One in which the program's
own code ran on at compile time would run on again, so it is kept back until it
changes or the sync asks to `retry`. When nothing of the program's was running
(`live.nrepl/ran-on?`: live's lowering and the library's macros are compile-time
code too), none of the sync lands, and the next sends it all again. A `land`
lands all of the held change or none: while a form is kept back nothing lands,
and the files stay held. A constant not computed again with the function that
landed is `(not-computed-again …)` in every sync, not only the first, until it
is computed (`retry`, or the function changed), defined again or deleted
(`live.rt/Owed`; research round 51; tests/running/after_interrupt.py). Not cancelled: a C call made at
compile time, until it returns, and Coil's own check and code generation,
which run no program code. An edit that waits behind an expression says which it is (`the
expression sent as `N``) and for how long. An interrupt of an id nothing runs
or compiles is answered `interrupt-id-mismatch`.

Code the compiler runs at compile time for an edit (a `comptime` that calls a
live function) runs on the compiler's own thread, and a failure there (a
cancel, a panic, its stack spent) ends that thread wherever it is: a lock it
held would stay held, and every request of the program would wait on it
(research round 44, live-coil-2-bugs c5auqy8x4ff). So a live call outside a
region takes no lock: each function is said once by its stub's own flag, and
the count of them is atomic. The compiler's thread, which Coil names
(`jit-compile-time-thread?`), is not said nor counted, enters no region, and
calling a paused function fails its compile at once, naming the function: the
function's redefinition cannot land before the compile ends (research round
45). What live says of it reaches the client: Coil's diagnostic says only that
code run at compile time aborted, so live's reason is put ahead of it in the
eval's error, in a sync's record of the form, and in what a constant not
computed again says (`live.rt/compile-time-why`; research round 47). The running scenarios give each step 300 s, as the in-process ones do: an
edit that waits says so meanwhile, and a step that never ends is a failure,
not a hung suite.

A thread's place at the gate (its `Member`, made the first time it calls a
live function, enters a region or runs an expression) goes when the thread
ends: the key that holds it has a destructor (`live.rt/member-gone`), which
lets go of what the place still held and takes it out of the gate's list.
Each expression a client sends runs on a thread of its own, so before this a
program kept one place for every expression it had ever run (research round
46; tests/running/members.py).

An edit that gives a paused function another signature, while a thread waits
on it, is refused as `old-code-in-use` (`live.rt/strands?`; research round
22): the thread is in code that calls it with the signature it had, and could
not go on. Defined again with that signature it lands at once and the thread
goes on; the retype can follow. An edit that only compiles a paused function
again, as what uses a type it changes, does not define it again: one that
lays out anew what a thread parked on it holds waits for that thread, as for
any (ruling 6).

An edit that only defines paused functions again, and lays nothing out anew,
lands without waiting for threads inside their regions (`publish-fix-begin!`;
Jimmy, 2026-11-29): no thread runs what it replaces, and a thread may be held
in its region by a lock that a thread waiting on the function holds, which it
lets go once the function is defined again. It waits only for an edit or an
expression that has the program, and what earlier edits retired is not given
back after it, but with a later one.

Code that is retired is given back (`jit-reclaim-retired!`) after each edit that
lands and each expression that compiles, once no thread can be running it
(`live.rt/retired-clear?`; research round 52): no thread was parked or in a
blocking call as the last edit took the program, no live function has been seen
to run outside every region, and no edit's migrations run still. What cannot go
then goes with a later one. The rest of what a program can go on pointing at is
Coil's to keep: a session's constant data and static cells, one copy of each
constant, and code whose address was taken other than by a name live retired (an
anonymous function, a generic's instance, a trait object's table). From round 48
to 52 nothing was given back, as Coil freed those too and the program read freed
memory. tests/running/kept_data.py and reclaim_running.py hold both to it.

Not done: a library's functions that run outside its callbacks (Veneer's
event loop itself) run outside every region.

An edit may write several modules. One entry, `(live/commit)`, lands all of it.

### Versions a name had

A call reaches the newest code the function had with the types it was compiled
for (coexist §18.2). A `defn*` is compiled once, and so is a function value, so
each goes on calling a function that is deleted or given other types. That
version stays an entry of live's table (research round 57), under a key that
says its types: `say as [i64] (-> i64)`, or `area of Dog as [(ptr Dog)] (-> i64)`
for a method.

- A definition of the name with the same types takes its cell back, and what
  still calls it runs the new code: a function cut from a file and pasted back,
  or given other types and then the types it had. Parameters given other names
  are the same types, and the same cell.
- An edit that lays out anew what it reads, or computes again a constant it
  has, compiles it again, as it does the program's functions. Without that it
  went on reading where the values were.
- Deleting what it calls, or giving that other types, does not check it again:
  what it calls is kept as a version too.
- One that no longer checks is paused. The edit's reply says `(paused say …)`
  with who still calls it, when a `defn*` does, itself or through another
  version. Otherwise only a function value can reach it, and a thread that
  calls one waits, as at any paused function.
- There is one for each signature a name has had, however often it is edited.
  live cannot tell that no function value of one is left, so it does not go.

### The game

`game/play.py` builds an empty window (`game/src`), starts it, and writes a
game into it over nREPL, one edit after another (`game/steps/*.scn`), checking
what the running game holds after each: new modules, structs and sums that
change under the objects the game holds, a trait and its trait objects, the
window's own module. `--keep` leaves the game running to be played (arrows,
space, P).

`game/play_files.py` writes the same game the way an agent works on a live
program: it edits the game's files (in a copy of `game/`) and asks the
running game to sync them after each step, with migrations as files in
`.live/migrations/`. Every step's checks hold as in `play.py`, and at the end
the files, built afresh, are the game: it builds and runs.

### The demo

`demo/run.sh` builds and starts the bouncing balls (`demo/src/balls`, a native
window) and its editor (`demo/editor`): the scene's source, seven steps to
apply in order (`demo/steps`), and any number in the source drags. Both windows
are Coil on Veneer (`../veneer`).

## Tests

`scripts/test.sh` runs everything:

- `tests/*_host.coil` and `tests/scenarios/*.scn` in a compiler session
  (`tests/scenarios.coil` is the runner);
- the same scenario files against built programs over nREPL
  (`tests/running/run.py`: a scenario's first edit is the program), and the
  ones that need a built program (`tests/running/scenarios/*.scn`);
- memory across many edits (`tests/running/soak.py`): a function defined again
  costs a few KB an edit, the compiler state each submission keeps. A type laid
  out anew costs about 120 KB an edit, the generic instances Coil keeps of each
  retired version of the type (`live-coil-factory-bugs`; reproduction
  `bugs/retired_type_instances.coil`), and is held to a budget until Coil gives
  them back. What live defines for an edit only to land it (the types' values
  as they were, a global's old cell accessor, a module's part of the edit, a
  migration) is retired by the next submission;
- what a build costs as a program grows (`tests/running/build_size.py`): live's
  transform goes through every form, and what it makes is kept until it returns, so a
  look at the whole module for each of its forms costs the square of the module. A
  `for` asks for its end at every turn: an end that goes through the module
  (`own-module?`) is worked out before the loop (research round 68);
- Coil's example programs built as live programs, which must behave as their
  plain builds do (`tests/running/examples.py`, when `../coil` is there).

Plan, measurements and open decisions:
[coil-live-compiler-plan](pad://coil-live-compiler-plan).
