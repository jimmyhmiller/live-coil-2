# `--emit-state` drops the metaprograms a build uses (coil 3cf60781)

In this directory, with no live in it:

    coil build --profile live -o a                        # "noisy saw a module"
    coil build --profile live --emit-state a.state -o a   # nothing
    coil build --use noisy --emit-state a.state -o a      # nothing

coil-reference says "noisy saw a module" in all three. A live program is built
with `--profile live --emit-state`, so on 3cf60781 it runs and never serves:
tests/running/watch.py, builds.py and cli.py.
