#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
: "$TEST_ROOT"
test -f "$TEST_ROOT/store/screens.json"
export CASE_JS="$PWD/Tests/Exercise.js"
app="$TEST_ROOT/ScreenFixture.app/Contents"
mkdir -p "$app/Resources" "$app/MacOS"
cp Picker/desk.css Picker/desk.js Picker/index.html "$app/Resources/"
cp Picker/Info.plist "$app/Info.plist"
plutil -replace CFBundleIdentifier -string 'local.yao.ScreenFixture' "$app/Info.plist"
xcrun swiftc -swift-version 5 -D SCREEN_FIXTURE -target "$(uname -m)-apple-macosx15.0" \
    Support.swift Imaging.swift Picker/*.swift Tests/Web.swift -o "$app/MacOS/ScreenPicker"
codesign --force -s - "$TEST_ROOT/ScreenFixture.app"
"$app/MacOS/ScreenPicker"
