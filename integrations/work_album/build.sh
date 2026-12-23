#!/bin/sh
# 用法：sh build.sh <model.json> [输出目录]。模型含个人数据，只放本机，不提交。
set -eu
umask 077
model="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
output="${2:-$HOME/Applications}"
cd "$(dirname "$0")"
work="$(mktemp -d)"
swiftc -swift-version 5 Decide.swift Tests/main.swift -o "$work/test"
"$work/test"
app="$work/工作相簿.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$output"
cp Info.plist "$app/Contents/"
cp "$model" "$app/Contents/Resources/model.json"
swiftc -swift-version 5 -O Decide.swift main.swift -o "$app/Contents/MacOS/WorkAlbum"
codesign --force --sign - --entitlements App.entitlements "$app"
codesign --verify --strict "$app"
if [ -e "$output/工作相簿.app" ]; then
    echo "已存在 $output/工作相簿.app，请先移走旧版。新版在 $app" >&2
    exit 1
fi
mv "$app" "$output/"
printf '%s\n' "$output/工作相簿.app"
