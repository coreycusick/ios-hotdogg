#!/bin/bash
# No notification permission prompts on the phone (2026-11-27): build libsweet-sbquiet.dylib (userland/jb/sbquiet.m,
# arm64e, PAC-lowered), install it as /usr/lib/sbquiet.dylib, and add it to SpringBoard's executable
# (tools/insert-dylib.py), re-signed ad hoc with SpringBoard's own entitlements; the original stays as
# SpringBoard.pre-sbquiet. SpringBoard restarts (a respring). Run on the Mac; the phone is `ssh guac`.
#   tools/sbquiet-install.sh          install
#   tools/sbquiet-install.sh --undo   put SpringBoard's original back and respring
# ios-sweet, MIT.
set -euo pipefail
TOOLS=$(cd "$(dirname "$0")" && pwd)
SB=/System/Library/CoreServices/SpringBoard.app/SpringBoard
if [ "${1:-}" = "--undo" ]; then
	ssh guac "[ -f $SB.pre-sbquiet ] && cp -p $SB.pre-sbquiet $SB.new && mv $SB.new $SB && killall SpringBoard; ls -l $SB*"
	exit 0
fi
W=$(mktemp -d /tmp/sbquiet.XXXXXX)
trap 'rm -rf "$W"' EXIT
SDK=$(xcrun --sdk iphoneos --show-sdk-path)
xcrun --sdk iphoneos clang -arch arm64e -mios-version-min=16.0 -isysroot "$SDK" -O2 -fobjc-arc -dynamiclib \
	-install_name /usr/lib/sbquiet.dylib -o "$W/libsweet-sbquiet.dylib" "$TOOLS/../userland/jb/sbquiet.m" \
	-framework Foundation -Wl,-not_for_dyld_shared_cache
codesign -f -s - "$W/libsweet-sbquiet.dylib"
python3 "$TOOLS/pac/lower-macho.py" "$W/libsweet-sbquiet.dylib"
ssh guac 'cat > /usr/lib/sbquiet.dylib.new' < "$W/libsweet-sbquiet.dylib"
ssh guac 'mv /usr/lib/sbquiet.dylib.new /usr/lib/sbquiet.dylib'

# SpringBoard: start from the original if this ran before
ssh guac "if [ -f $SB.pre-sbquiet ]; then cat $SB.pre-sbquiet; else cat $SB; fi" > "$W/SpringBoard"
codesign -d --entitlements :- "$W/SpringBoard" > "$W/ents.plist" 2>/dev/null
[ -s "$W/ents.plist" ] || { echo "SpringBoard's entitlements could not be read; stopping"; exit 1; }
python3 "$TOOLS/insert-dylib.py" "$W/SpringBoard" /usr/lib/sbquiet.dylib --make-room
codesign -f -s - --entitlements "$W/ents.plist" "$W/SpringBoard"
ssh guac "cat > $SB.new" < "$W/SpringBoard"
ssh guac "[ -f $SB.pre-sbquiet ] || cp -p $SB $SB.pre-sbquiet; chmod 755 $SB.new && mv $SB.new $SB && ls -l $SB*"
ssh guac 'touch /var/local/gl.log; chmod 666 /var/local/gl.log; killall SpringBoard'
sleep 8
ssh guac 'grep "SBQ\[" /var/local/gl.log | tail -2'
echo "done; undo with: tools/sbquiet-install.sh --undo"
