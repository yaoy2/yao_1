#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
TEST_ROOT="$(mktemp -d -t ScreenPickerTests)"
export TEST_ROOT
node --check Picker/desk.js
python3 -B -m unittest discover -s Tests -p 'test_*.py'
if grep -Eq 'performChanges|ChangeRequest|[.]isFavorite[[:space:]]*=' Collector/*.swift Support.swift; then
    echo 'Photo library writes are disallowed in the screenshot collector.' >&2
    exit 1
fi
if grep -Eq '^import (Photos|PhotosUI)' Picker/*.swift Support.swift Imaging.swift; then
    echo 'The picker must be independent of Photos.' >&2
    exit 1
fi
xcrun swiftc -swift-version 5 -warnings-as-errors -target "$(uname -m)-apple-macosx15.0" \
    -typecheck Support.swift Collector/main.swift
xcrun swiftc -swift-version 5 -warnings-as-errors -target "$(uname -m)-apple-macosx15.0" \
    -typecheck Support.swift Imaging.swift Analysis/main.swift
xcrun swiftc -swift-version 5 -warnings-as-errors -target "$(uname -m)-apple-macosx15.0" \
    -typecheck Support.swift Imaging.swift Picker/*.swift
./Tests/core.sh
./Tests/ui.sh
