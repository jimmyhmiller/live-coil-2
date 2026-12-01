# A comptime cancelled once is not compiled again

In a JIT session, `(const N (comptime (spin 1)))` is cancelled with
`jit-cancel!` while its compile-time evaluation runs. Sending the same form
again is refused at once with `call to undefined function 'hoisted$0'`. It
should run again (and here be cancelled again). No live code is involved.

    coil run host.coil

Observed (output.txt): `first -> 1 cancelled? true` with the cancel
diagnostics, then `again -> 1 cancelled? false` with:

    error: in 'const app.N': call to undefined function 'hoisted$0'

Expected: `again` runs `spin` again, so the second canceller cancels it and the
diagnostic again says compile-time evaluation was cancelled.

Coil: main 637e96ad. In live this shows as `live sync --retry` (and any resend
of a cancelled comptime) failing with `hoisted$N`.
