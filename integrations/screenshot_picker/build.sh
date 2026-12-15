#!/bin/sh
# Build the offline picker and the separate read-only helper in a new directory.
set -eu
umask 077
: "$1"
mkdir -p "$1"
dest="$(cd "$1" && pwd)"
cd "$(dirname "$0")"
app="$dest/截图分拣.app"
if test -e "$app" || test -e "$dest/截图归集.app"; then
    echo '请使用新的构建文件夹。' >&2
    exit 1
fi
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp Picker/Info.plist "$app/Contents/Info.plist"
cp Picker/desk.css Picker/desk.js Picker/index.html "$app/Contents/Resources/"
icons="$(mktemp -d -t ScreenPickerIcon)/Shots.iconset"
mkdir -p "$icons"
xcrun swift Build/Icon.swift "$icons"
iconutil -c icns "$icons" -o "$app/Contents/Resources/ScreenPicker.icns"
target="$(uname -m)-apple-macosx15.0"
xcrun swiftc -target "$target" -swift-version 5 -O -whole-module-optimization \
    Support.swift Imaging.swift Picker/*.swift -o "$app/Contents/MacOS/ScreenPicker"
codesign -s - --force "$app"
codesign --verify --deep --strict "$app"
xcrun swiftc -target "$target" -swift-version 5 -O -whole-module-optimization \
    Support.swift Imaging.swift Analysis/main.swift -o "$dest/analyze"
./Collector/build.sh "$dest"
