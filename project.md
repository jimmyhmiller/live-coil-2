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
  with Coil's diagnostic, or `not-implemented` for a change to a struct, sum
  type, trait, alias, global or constant the program already defines. When the
  program's state file is missing or is another build's, every `eval` replies
  `state-unavailable` and says where it looked.

What is live: every `defn` of the program (generic or not, with pattern or
constant type parameters) and every method of its impls. A `defn*`, a function
that takes or returns `Code`, and a function with a calling convention of its
own (`:cc`) are compiled as written.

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
