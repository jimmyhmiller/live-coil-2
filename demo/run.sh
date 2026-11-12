#!/usr/bin/env bash
# The bouncing balls, live: builds the program and its editor, starts both, and
# stops the program when the editor quits.
#
#     demo/run.sh            (compiler from $COIL, else `coil`)
set -euo pipefail
cd "$(dirname "$0")"
COIL=${COIL:-$(command -v coil)}
mkdir -p build
# the program, with the compiler state its edits continue from
"$COIL" build -o build/balls --emit-state build/balls.state
(cd editor && "$COIL" build -o ../build/editor)
rm -f build/.nrepl-port
(cd build && exec ./balls) > build/balls.log 2>&1 &
balls=$!
trap 'kill "$balls" 2>/dev/null || true' EXIT
# the program writes the port it serves once it is listening
for _ in $(seq 1 100); do
  [ -s build/.nrepl-port ] && break
  kill -0 "$balls" 2>/dev/null || { echo "the program stopped:"; cat build/balls.log; exit 1; }
  perl -e 'select(undef, undef, undef, 0.1)'
done
[ -s build/.nrepl-port ] || { echo "the program did not start serving edits"; exit 1; }
build/editor "$(cat build/.nrepl-port)" src/balls/scene.coil steps/*.coil
