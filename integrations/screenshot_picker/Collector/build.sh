#!/bin/sh
set -eu
umask 077
app="$1/截图归集.app"
cd "$(dirname "$0")/.."
mkdir -p "$app/Contents/MacOS"
cp Collector/Info.plist "$app/Contents/Info.plist"
xcrun swiftc -swift-version 5 -O -whole-module-optimization -target "$(uname -m)-apple-macosx15.0" \
    Support.swift Collector/main.swift -o "$app/Contents/MacOS/ScreenCollector"
codesign --force -s - "$app"
codesign --verify --strict "$app"
