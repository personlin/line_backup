#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-.venv/bin/python}"
export PYINSTALLER_CONFIG_DIR="$PWD/build/pyinstaller-cache"
mkdir -p build dist
bash scripts/icon.sh
version="$(cat VERSION)"
if [[ ! "$version" =~ ^[0-9]+[.][0-9]+[.][0-9]+$ ]]; then exit 1; fi
"$python_bin" -m PyInstaller --noconfirm --windowed --onedir --name LineBackup \
  --osx-bundle-identifier io.github.personlin.LineBackup --specpath build --icon "$PWD/build/LineBackup.icns" \
  --add-data "$PWD/LICENSE:." --add-data "$PWD/ui:ui" --recursive-copy-metadata pymobiledevice3 --collect-data pymobiledevice3 \
  --exclude-module IPython --exclude-module pytest --exclude-module tkinter \
  "$PWD/app.py"
app="$PWD/dist/LineBackup.app"
plutil -replace CFBundleShortVersionString -string "$version" "$app/Contents/Info.plist"
plutil -insert CFBundleVersion -string "$version" "$app/Contents/Info.plist"
cmp LICENSE "$app/Contents/Resources/LICENSE"
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"
"$app/Contents/MacOS/LineBackup" --self-test
"$python_bin" scripts/smoke.py "$app/Contents/MacOS/LineBackup"
stage="$(mktemp -d "$PWD/build/installer.XXXXXX")"
ditto "$app" "$stage/LineBackup.app"
cp LICENSE "$stage/LICENSE.txt"
ln -s /Applications "$stage/Applications"
name="LineBackup-$(uname -m).dmg"
hdiutil create -quiet -ov -format UDZO -volname LineBackup -srcfolder "$stage" "dist/$name"
hdiutil verify -quiet "dist/$name"
(cd dist && shasum -a 256 "$name" > "$name.sha256" && shasum -a 256 -c "$name.sha256")
