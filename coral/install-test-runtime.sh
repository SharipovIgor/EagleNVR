#!/bin/sh
# Acquire the official testing runtime on the destination. Do not redistribute it.
set -eu
[ "$#" -eq 1 ] && [ "$1" = "--accept-upstream-test-license" ] || {
  echo 'Testing only. Read coral/README.md and the upstream license, then use --accept-upstream-test-license.' >&2
  exit 2
}
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { echo 'Linux x86_64 required.' >&2; exit 2; }
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT HUP INT TERM
zip="$w/runtime.zip"
url=https://github.com/google-coral/libedgetpu/releases/download/release-grouper/edgetpu_runtime_20221024.zip
curl -fLsS --retry 2 --max-time 120 "$url" -o "$zip"
echo "7f17d85e6f21ec861af3f9168043a7ec351b80e08c9f168013ab68e99410aee2  $zip" | sha256sum -c -
unzip -p "$zip" edgetpu_runtime/libedgetpu/LICENSE > "$w/UPSTREAM-LICENSE"
unzip -p "$zip" edgetpu_runtime/libedgetpu/throttled/k8/libedgetpu.so.1.0 > "$w/libedgetpu.so.1"
(cd "$w"; sha256sum -c "$here/testing-runtime.sha256")
dir="$here/runtime-local"
[ ! -L "$dir" ] || { echo 'Unexpected runtime folder symlink.' >&2;exit 1; }
install -d -m 0755 "$dir"
test ! -L "$dir/libedgetpu.so.1"
install -m 0644 "$w/libedgetpu.so.1" "$dir/libedgetpu.so.1.new"
mv -f "$dir/libedgetpu.so.1.new" "$dir/libedgetpu.so.1"
install -m 0644 "$w/UPSTREAM-LICENSE" "$dir/UPSTREAM-LICENSE"
python3 - "$dir/libedgetpu.so.1" <<'PY'
import ctypes,sys
lib=ctypes.CDLL(sys.argv[1])
lib.edgetpu_version.restype=ctypes.c_char_p
print('Official Coral testing runtime:',lib.edgetpu_version().decode())
PY
