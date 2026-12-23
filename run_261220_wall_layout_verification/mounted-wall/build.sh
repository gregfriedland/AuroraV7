#!/bin/bash
# Run on the Pi with a git archive of the pinned PWM fork.
set -euo pipefail
archive=${1:?Expected a .tar.gz from git archive}
here=$(cd "$(dirname "$0")" && pwd)
pin=c8657616ca4ac3c2876055c152099edd0ce5e0bd
[[ $(gzip -dc "$archive" | { git get-tar-commit-id; cat >/dev/null; }) == "$pin" ]]
mkdir "$here/stage"
tar -xzf "$archive" -C "$here/stage"
cd "$here/stage"
cp "$here/lib/spwm-helpers.cc" lib/
cp "$here/examples-api-use/demo-main.cc" examples-api-use/
sha256sum -c <<'HASHES'
f64e301d2582de0f4307f1d92550b98463ec47119471b01cf0a1ae3c6efd9397  lib/spwm-helpers.cc
3dc0ae4a74c92f52efa9937daaa4243b1ca6ecca6189663b827374acd0d8dc2b  examples-api-use/demo-main.cc
HASHES
make -B -C lib -j2 USER_DEFINES=-DSPWM_EXPERIMENTAL_FM6373_SYNC8 librgbmatrix.a
g++ -O3 -std=c++11 -Wall -Wextra -Wno-unused-parameter -Iinclude \
  examples-api-use/demo-main.cc lib/librgbmatrix.a -lrt -lm -lpthread -o "$here/line-test"
sha256sum "$here"/{line-test,stage/lib/spwm-helpers.cc,stage/examples-api-use/demo-main.cc,stage/lib/librgbmatrix.a} > "$here/hashes"
