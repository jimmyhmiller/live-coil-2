# A macro call given to `+`, `-` or `*` of three or more integers is not expanded in what a transform is handed

A transform after the check (`transform-once`) is handed the program with its
macros expanded. In `(+ 0 (ten 10) (ten 20))`, of integers, `ten` a macro, it is
handed `(ten 10)` and `(ten 20)` as they are written.

    COIL_NAMESPACE_ROOTS=. coil run unexpanded_argument.coil

coil-reference prints `f` with no `ten` and no `for` in it; coil e3918d5b leaves
them. The program itself is right: it prints 39 with both.

It is so for `+`, `-` and `*` with three or more integer arguments, and for what is
inside an argument (a `for` in a `let`). With two arguments, with floats inside a
`cast`, and in every other place tried (calls, methods, generics, `and`, `<`, `=`,
structs, vectors, `match`, `cond`, `println`) it is expanded.

live finds the storage a function owns there (`stored`), and puts the point where a
loop can be interrupted (`with-loop-points`). Storage a macro asks for in such an
argument starts anew with each edit to the function, with nothing said, and a loop in
one is not stopped by an interrupt, which is answered `done`: it runs on, and the
client's next request is not answered (`tests/running/arguments.py`).
