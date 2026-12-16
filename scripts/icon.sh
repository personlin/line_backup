#!/bin/bash
set -eu
mkdir -p build/LineBackup.iconset
swift -module-cache-path "$PWD/build/swift-cache" scripts/icon.swift
iconutil -c icns build/LineBackup.iconset
