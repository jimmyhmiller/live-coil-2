# After a compile-time panic through program code, the next overflow spins (coil 9224c555)

`python3 probe.py <live-coil-2 dir> coil stubpanic` builds a live program,
redefines `fsum` to panic, and computes `(const B (comptime (fsum 1)))`: refused
cleanly ("code run at compile time aborted"). It then computes
`(const R (comptime (rec 0)))` with `rec` recursing without end: no answer, and
the compile thread spins at the first stack touch of a live call
(live.rt/ready-gate). Mode `boom` (a panic with no program frame on the stack)
and mode `rec` (no panic before) both overflow cleanly in under a second.
