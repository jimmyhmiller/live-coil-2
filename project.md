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
  with Coil's diagnostic, or `not-implemented` for a change to an alias or a
  constant the program already defines. When the
  program's state file is missing or is another build's, every `eval` replies
  `state-unavailable` and says where it looked.

What is live: every `defn` of the program (generic or not, with pattern or
constant type parameters), every method of its impls, every struct and every
sum. A
`defn*`, a function that takes or returns `Code`, and a function with a calling
convention of its own (`:cc`) are compiled as written.

### Changing a struct or a sum

Send the definition again as it is to be. The type is laid out as it is
written, at whatever size that is, and every value of it the program holds is
built again: in a global, in a list, inside another struct, inside an
`Option` or any other generic. Every type of the program that names the
changed one is laid out again with it, in whatever module it is. A generic struct or sum is edited the same way,
and each of its instances is built again.

- A field the struct keeps (same name, same type) keeps its value.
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
  that variant still, wherever it is now in the sum. One the edit removes or
  gives other fields takes `(live/becomes Shape Square (Box :w side :h side))`,
  which reads the old variant's fields by name.
- A function that uses the type is compiled again against it, or paused when
  it no longer typechecks (a constructor that does not name a new field, a
  match that does not cover a new variant). Impls and derives are declared
  again.
- A global that depends on the type is defined again from its source, and
  what its cell held is carried into the new one. Defining any global again is
  an edit like any other: a cell (`var-static`, `alloc-static`) keeps its
  value, and a constant is what its source says now.
- Storage a function owns, `(primitive/alloc-static T)` written in the body
  of a function or a method, is a global of the program under a name of
  live's (`counter--static0`): it holds what it held when the function is
  defined again, and is built again with its type. A generic function's is
  each instance's own, and is not; neither is storage a macro's expansion
  asks for.
- A trait object that may be of a changed type is made again, and the object
  it points at built again as its type is now: where the edit has put it,
  when it is a global's cell, and otherwise in memory of its own from
  `malloc`. Two trait objects of one object are of one object still. The
  memory the object had is left as it is: nothing says who owns it.

What an edit cannot reach, it does not build again:

- a value the program reaches only through a raw pointer (`(ptr T)` fields are
  copied as pointers). `(live/migrate BODY…)`, code of the edit that runs once
  as the edit lands, is for those;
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

A migration that calls a paused function waits there, as any thread does; the
edit that redefines the function has to come over another connection.

An edit to a type compiles at most sixteen of the functions that use it
itself (`(live/eager N)` in the edit says another number) and reports the rest
as `(deferred f)`. Each of those is compiled when it is first called, or when
the nREPL server's own thread gets to it, a module's together; one that no
longer typechecks is paused then, which the program says on standard error. A
program that does not serve edits compiles everything in the edit.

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
it waits. After a second it tells its client what it is waiting for, as an
nREPL `err` message, and again every five seconds; it lands the moment the
last region ends.

What the program has to do for that to be sound:

- Everything a thread runs of the program, it runs inside a region. The
  function that holds a thread's loop, and the function a callback enters by,
  is a `defn*` whose body is little more than the region: a function that never
  returns cannot be edited anyway. `game/src/game/play.coil` (`run`) and
  `game/src/game/canvas.coil` (`paint`, `repaint`, `rest`) are the pattern.
- Nothing an edit can change is carried from one region to the next. What the
  program holds is in its globals, which an edit builds again; a local of the
  loop's function is not.
- A thread does not block for long inside a region. `(live/blocking BODY…)`
  leaves the region for BODY, a call that calls nothing of the program's. An
  edit that only redefines functions lands meanwhile. One that lays values out
  anew (it changes a type, or defines a global again) waits for the thread to
  come back and end its region, because the functions it is in hold what they
  held. Blocking between two regions costs nothing and holds nothing up.

A module that imports `live` has each of its functions said, once, on standard
error, when it runs with no thread inside a region: `live: NAME ran outside a
region`. The check is one load in the function's stub (a billion calls measured
the same with and without it) and sees a stray call only when no other thread
is inside a region at that moment, which a program whose threads rest between
frames reaches within a few frames. A library the program uses, which does not
import `live`, is live and edited like any other module, and is not checked.

An expression sent over nREPL runs with the program to itself, as an edit
lands: it and a thread's region never run at once, so it may change what a
frame reads. One that blocks wraps the wait in `live/blocking`.

Not done: an edit that lays values out anew waits for every thread in
`live/blocking`, whatever its functions hold. Waiting only for threads whose
functions use the changed type needs the compiler to say which function a
return address is in. While an edit waits, the session is busy: an expression
sent meanwhile is answered after it. A thread parked on a paused function is
not waited for, as before.

An edit may write several modules. One entry, `(live/commit)`, lands all of it.

### The game

`game/play.py` builds an empty window (`game/src`), starts it, and writes a
game into it over nREPL, one edit after another (`game/steps/*.scn`), checking
what the running game holds after each: new modules, structs and sums that
change under the objects the game holds, a trait and its trait objects, the
window's own module. `--keep` leaves the game running to be played (arrows,
space, P).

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
- Coil's example programs built as live programs, which must behave as their
  plain builds do (`tests/running/examples.py`, when `../coil` is there).

Plan, measurements and open decisions:
[coil-live-compiler-plan](pad://coil-live-compiler-plan).
