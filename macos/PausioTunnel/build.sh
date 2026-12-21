#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "Build requires macOS and Xcode Command Line Tools." >&2; exit 1; }
mkdir -p build
app="build/Pausio Tunnel.app"
mkdir -p "$app/Contents/MacOS"
cp Info.plist "$app/Contents/Info.plist"
MACOSX_DEPLOYMENT_TARGET=13.0 xcrun swiftc -swift-version 5 -O Sources/*.swift -o "$app/Contents/MacOS/PausioTunnel"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
echo "$PWD/$app"
