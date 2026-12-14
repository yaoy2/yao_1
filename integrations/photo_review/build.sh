#!/bin/sh
# Usage: sh build.sh [output directory]
set -eu
umask 077
output="${1:-$HOME/Applications}"
mkdir -p "$output"
app="$(cd "$output" && pwd)/照片甄选.app"
cd "$(dirname "$0")"
if [ -e "$app" ]; then
    echo "目标已存在，请选择新的构建位置。" >&2
    exit 1
fi
mkdir -p "$app/Contents/MacOS"
cp Info.plist "$app/Contents/Info.plist"
icons="$(mktemp -d -t PhotoDeskIcon)/PhotoDesk.iconset"
mkdir -p "$icons" "$app/Contents/Resources"
xcrun swift Build/Icon.swift "$icons"
iconutil -c icns "$icons" -o "$app/Contents/Resources/PhotoDesk.icns"
arch=$(uname -m)
xcrun swiftc -swift-version 5 -target "$arch-apple-macosx15.0" -O -whole-module-optimization \
    ./*.swift -o "$app/Contents/MacOS/PhotoDesk"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
printf '%s\n' "$app"
