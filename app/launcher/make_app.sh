#!/bin/zsh
# Builds "Household Budgeter.app" in the repo folder: a Dock-friendly launcher with its own icon.
# Run from anywhere:  zsh app/launcher/make_app.sh
set -e
HERE="${0:A:h}"
REPO="${HERE:h:h}"
APP="$REPO/Household Budgeter.app"
TMP="$(mktemp -d)"

rm -rf "$APP"
osacompile -o "$APP" "$HERE/launcher.applescript"

# The icon: drawn by icon.swift, then turned into the sizes macOS wants.
swift "$HERE/icon.swift" "$TMP/icon.png"
mkdir "$TMP/icon.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s "$TMP/icon.png" --out "$TMP/icon.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) "$TMP/icon.png" --out "$TMP/icon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$TMP/icon.iconset" -o "$APP/Contents/Resources/applet.icns"
touch "$APP"
rm -rf "$TMP"
echo "Made $APP. Drag it to your Dock to start the app with one click."
