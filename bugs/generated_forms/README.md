# code-from-user? and the forms live generates

`coil build -o /tmp/gf --emit-state /tmp/gf.state` here prints, for each top-level
form of the module `app.other`, whether Coil counts it as the user's
(`code-from-user?`). `app.other` does not import `live`; live makes it live as part
of the program, and every form it adds there prints `user=true`. In `app`, which
imports `live`, the same forms are false (change the module `tools/look.coil` looks
at). Filed in the coil-bugs pad, 2026-11-18.
