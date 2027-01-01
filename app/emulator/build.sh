#!/bin/sh
# usage: sh build.sh /path/to/Leibniz
#   git clone https://github.com/pablomarx/Leibniz; git -C Leibniz checkout b4334f1; git -C Leibniz apply .../leibniz.patch
set -e
H=$(cd "$(dirname "$0")" && pwd); L=$1/emu-core; T=$(mktemp -d)
F="-O2 -w -fPIC -std=gnu99 -DDISABLE_DEBUGGER=1 -DHOST_WORDS_BIGENDIAN=1 -I$L"
clang $F -c -Dtime=emclock "$L/runt.c" -o "$T/runt.o"          # emulated clock instead of the Mac's
clang $F -shared -o "$H/libemu.dylib" "$H/harness.c" "$T/runt.o" $(ls "$L"/*.c | grep -v 'main.c\|sdlnewton\|monitor.c\|linenoise\|/runt.c')
rm -r "$T"
