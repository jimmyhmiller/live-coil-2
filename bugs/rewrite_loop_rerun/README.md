# The transform is run again on an expanded module, without `(lowered)`

With coil d39cb843, building with `--emit-state` a live module that has a
`loop` in a function runs live's transform twice. The second run is given the
module after expansion (`let*`, gensyms), with the `(lowered)` form the first
run returned dropped. live therefore lowers it again and refuses every function
as "defined twice". A module without a `loop` is transformed once. A plain build
(without `--emit-state`) and coil-reference both build it.

    COIL_NAMESPACE_ROOTS=../../src coil build main.coil -o main --emit-state main.state

Observed:

    error: live: `spin` is defined twice in this module
    error: live: `base` is defined twice in this module

Expected: `wrote main` / `wrote main.state`, as coil-reference (dc0424667b02) gives.
