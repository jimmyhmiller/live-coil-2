# What a top-level macro call defines is not visible to a BeforeExpand transform

live's transform runs before expansion (`:phase (phase/BeforeExpand)`). A
top-level `(defclosure offset [(p Point)] [(k i64)] i64 BODY)` from
`coil.closure` is still the macro call there; it later expands to
`offset-env`, `offset-code` (a `defn*`), `offset-new` and `offset-call`.

Sending the same `defclosure` again with another BODY to a running program is
rejected by Coil with
`static definition 'app.offset-code' already exists; a metaprogram must give a replacement a distinct identity`.
live would say, in its own words, that a `defn*` is compiled once and for all
(Jimmy, 2026-11-29) and the change takes effect at restart, as it does for a
`defn*` written out. But it cannot tell which definitions the macro call
writes: `app.offset` is none of them.

Reproduction: live-research's `experiments/live-coil-2/r17/r17.closure-body.scn`, run by
`COIL_NAMESPACE_ROOTS=src:tests coil run tests/scenarios.coil -- PATH` in live-coil-2.

What would let live answer: a way for a BeforeExpand transform to learn the
definitions a top-level macro call expands to (or to expand it), or the
expansion's definitions passing through the transform before they are
declared.
