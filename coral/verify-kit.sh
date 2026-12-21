#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$here"
sha256sum -c coral/kit.sha256
(cd coral; sha256sum -c gasket-driver.sha256)
test ! -e coral/runtime-local/libedgetpu.so.1 || echo 'Destination has a separately installed runtime.'
printf '%s\n' 'Assets verified. Real Edge TPU inference requires attached Coral and an authorized runtime.'
