---
name: live-coil
description: Work on a Coil program that is running live (live-coil-2), changing it while it keeps its state. Use when a project's Coil.toml has a `[profile.live]` or depends on `live`, when a `.nrepl-port` is present beside Coil sources, when a SessionStart message says the project is a running live Coil program, or when an Edit's result starts with "live:".
---

# Working on a running live Coil program

The program is already running and keeps its state (the game's world, the
app's open documents). You change it by editing its source files, as usual.
Each Edit or Write of a `.coil` file is sent to the running program, and its
result comes back with the edit. You never restart it to see a change.

## The loop

1. Edit the files with Edit or Write. Make one coherent change per edit where
   you can; for a change that spans several saves, hold the files first
   (below). The program takes each file's forms as you
   save them, so a function written in two partial Edits runs half-written in
   between: change a function in one Edit. A file changed any other way (`sed`,
   a script, `cp`) is not sent with an edit's result: run `live sync` after it.
2. Read the result that comes back with the edit:
   - `live: the running program took: (redefined f) …` means it is running
     your change now. Check the behaviour (step 3).
   - `does not compile, so the program still runs the old one` comes with
     Coil's own diagnostic at the file and line. Fix that form, and only it.
     The rest of the save already landed. When it says next that, `with those
     left out, the rest … does not compile either`, fix the forms named
     before it first: the rest often fails only for lack of them.
   - `is PAUSED` means the edit changed something (a signature, a field, a
     variant) so that this function no longer typechecks, and any thread that
     calls it is waiting. The window may look frozen. Fix that function next.
   - `keeps these as they were until it RESTARTS` means you removed something
     no edit can take away (an impl, a `derive`), or changed a `defn*` (such
     as `main`), a macro, or a `:cc` function, which live does not give a
     running program again. The change takes effect on the next restart;
     everything else of the save landed. Restarting is the user's call: if
     you were asked not to restart, finish, and say that a restart is needed
     for it (`live sync` exits 1 until then).
   - `the running program already has the files as they are` means nothing
     was new.
3. Look at the running program with `live eval '(expression)' MODULE`, which
   evaluates in the program as it is now, against its real state. MODULE is
   where names resolve: name the module that defines (or imports) what you
   call. Any value prints: one with no `Display` as its fields or variant
   (`(Todo :title "a" :done false)`), a list as `[…]`, a pointer as what it
   points at. A list prints its first 100 elements and `… N more`; pass
   `--print-length N` (before the expression; -1 for all) to see more or
   fewer. Don't add prints and restart.

   Names resolve as in MODULE. For something MODULE does not import, put
   imports before the expression:
   `live eval '(import "coil.alloc" :as alloc) (alloc/malloc-allocator)' MODULE`.
   The module keeps them afterwards (Coil keeps a module's imports), but they
   are not in its file, so a file that uses them still needs its own import.

   An eval runs with the program to itself: it waits for the current frame
   (each `live/steady` region) to end, and no frame runs until it returns,
   so changing the program's state from it is safe; there is no race with
   the frame loop to work around.

   When checking your change needs the program in some state (a level
   loaded, a screen open, some records made), put it there yourself with
   `live eval`, calling the program's own functions as its input handling
   would (`(set-mode state (Playing))`, `(add-task! …)`). Handles a function
   needs (a platform, an arena, a window) are usually in the program's
   static storage: look for the accessor that holds what the main loop
   carries. Don't wait for a person to click there, unless they said to leave
   the program alone.
4. `live sync` says whether the program has everything the files say (exit
   0), or what is still missing (exit 1). In a project with a `[profile.live]`,
   `coil check --profile live` gives the same as warnings at each form. A turn
   does not end while something is missing.
5. A definition you send with `live eval` and no file says is *drift*: it
   runs, but a restart, which builds from the files, would lose it. Put it in
   its file when you mean to keep it.

## A change that spans several saves

Each save lands as soon as it is written. When a change is only whole after
several saves (a variant added to a sum and every `match` on it, a signature
and its callers in other files, a struct and the code that builds it), the
program would run each half-done step, and a function an early save breaks
is PAUSED, freezing its thread, until a later save fixes it. Hold the files
instead:

1. `live hold`. From now on each save is checked against the running program,
   with Coil's diagnostic if it does not compile, but nothing lands and
   nothing pauses. The result says what of the saved file is checked and
   waiting (and how many forms of other files are; `live sync` lists them
   all), and what would not land yet: a form that does not compile, or a function you have
   not changed that would have to pause (`b would have to pause …`: a caller
   still to update).
2. Make the change, in as many saves as it takes. Fix what the results say.
3. `live land` sends everything as one edit, whole or not at all: while
   anything would not land, none of it does and the files stay held. The end
   of the turn lands a hold too, and keeps you working when it cannot.

## Things that matter in a live program

- **Adding a struct field:** give it a default, `(hue i64 :default 20)`, so
  every value the program already holds can be rebuilt with it. Without one
  the edit waits, because live does not invent a value, and the result says
  what to write. A field whose value must come from the old object needs a
  migration. Migrations describe a change, not the program, so they don't go
  in the source. Write a file `.live/migrations/NNN-what.coil`, beside the
  program's `.nrepl-port`:

      (module app)
      (live/init Particle hue (* 2 (.x old)))

  Save the type change first: its result says the edit waits and gives the
  exact form to write. Then write the migration; it is sent with the edit
  that waits for it, and moved to `.live/migrations/applied/` once that
  lands. (A migration saved first is refused as for nothing the program has
  been asked to change yet, and waits until the type change is saved.) `live sync` sends it if no
  edit comes after. A migration for nothing the edit changes is refused, at
  its line. A changed sum's removed variant takes
  `(live/becomes Shape Square (Box :w side :h side))` the same way.
- **Code that runs once doesn't run again.** The code that builds the initial
  state is taken, but what it built already exists. Change the state with
  `live eval`, or restart if it must start over.
- **A `defn*` changes only on restart.** `main` and other `defn*`s hold a
  thread's loop or a callback's entry, and what calls them was compiled
  against them, so live does not give the running program a changed one: it
  waits for a restart (the result says so). Keep them thin: the loop calls
  plain `defn`s (`(live/steady (tick))`), and those are what you change.
- **A fresh start must build what the live program has.** A field's
  `:default` is how both get it: build kept structs with their constructor,
  which leaves defaulted fields out. Code that builds one some other way
  (`zeroed`, a field-by-field literal) needs the new field too, or a restart
  starts from something the running program never had.
- **Macros and `defn*`** are compiled as written: editing a macro does not
  re-expand the code that uses it. Restart for those.
- **Don't run a second copy** (`coil run`, `./build/...`) to try a change. It
  starts from nothing and loses the state you were looking at.
- **Check a fresh build somewhere else.** To see that the files build on
  their own, build to another path (`coil build -o build/check/app`, after
  `mkdir -p build/check`), never over the binary that is running.
- **Restart** only for what a result says needs it, or when the program has
  crashed. A restart builds from the files, so the files must hold
  everything. Something you sent only with `live eval` is lost on restart.

## Making a program live (only for development)

```toml
[dependencies]
live = { path = "path/to/live-coil-2" }

[profile.live]
inherits = "debug"
use = ["live", "live.nrepl", "live.check"]
```

Write threads' work as regions with `live.api`, `(import "live.api" :as live)`:
`(live/steady (frame))` around each frame or request, and `(live/blocking (wait))`
around a call that blocks. A plain `coil build` or `--release` is then the
program as written, with no compiler or server in it. Run the live build with
`coil build --profile live --emit-state build/live/app.state -o build/live/app`.
It serves nREPL from the start of `main` and follows its files by itself.

A project may instead depend on `live` in every build and call
`live/start-nrepl!` itself; then it has no `live` profile, and its own docs
say how it is built.
