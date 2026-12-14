#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
scratch=$(mktemp -d -t PhotoDeskTests)
python3 -B -m unittest discover -s Tests -p 'test_*.py'
swiftc -swift-version 5 Review.swift Tests/CoreTests.swift -o "$scratch/check"
"$scratch/check"
swiftc -swift-version 5 -target "$(uname -m)-apple-macosx15.0" -typecheck ./*.swift
