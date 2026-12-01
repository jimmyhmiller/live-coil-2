The rewritten compiler (coil d7dadf15): the first live edit of a fresh session,
two plain `defn`s, is refused by live's own check transform as if each name
were defined twice in the module and already in the program as a defn*.

    cd live-coil-2 && COIL_NAMESPACE_ROOTS=src coil run bugs/rewrite_first_edit/main.coil

Expected `rc 0` and no diagnostic (as on the compiler before the switch, at
live-coil-2 8806822, whose suite passed). Got `rc 1` and:
"live: `F` is defined twice in this module", the same for `G`, and
"live does not give a running program another defn* … `F` is already defined".
