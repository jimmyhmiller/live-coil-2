# Working in live-coil-2

Read `RULES.md` and `SPEC.md` (which builds on `spec/coexist-spec.html`) before
changing anything. Reviewers judge every change against them and send back
work that breaks them, however well it tests.

- Coil: run `coil guide` and read it before writing Coil. Never guess an API:
  `coil namespace coil.NAME`, `coil namespace coil.meta`, `coil guide jit`.
- The compiler is the source of truth for types and dependencies. If it does
  not provide something the semantic needs, file it in the `coil-bugs` pad
  (read that pad's instructions first) and finish `blocked`.
- `RULES.md`, `SPEC.md` and `spec/` are locked. Existing tests are add-only.
