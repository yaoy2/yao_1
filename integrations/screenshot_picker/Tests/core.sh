#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
if [ -z "$TEST_ROOT" ]; then exit 1; fi
xcrun swiftc -swift-version 5 -D SCREEN_FIXTURE -target "$(uname -m)-apple-macosx15.0" \
    Support.swift Imaging.swift Picker/Store.swift Picker/Disposal.swift Picker/Products.swift Picker/Export.swift Analysis/Layout.swift Tests/Core.swift -o "$TEST_ROOT/core"
"$TEST_ROOT/core"
