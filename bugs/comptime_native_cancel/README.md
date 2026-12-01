A `comptime` in a live program's submission that calls a live function runs
the program's compiled code (through the function's cell), which Coil does not
poll: `jit-cancel!` of the submission's ticket does not stop it.

    COIL_NAMESPACE_ROOTS=../../src:. coil build app.coil -o app --emit-state app.state
    python3 drive.py

`drive.py` evals `(const N (comptime (spin 1)))`, interrupts it after 1.5 s
(live calls `jit-cancel!` with the submission's ticket), and waits 15 s for
the eval's reply: none comes, and the program's stderr shows the loop of
`spin` keeps running on Coil's worker thread.
