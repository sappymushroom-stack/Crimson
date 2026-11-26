#!/bin/bash
# Builds /Applications/Crimson.app: open it from Launchpad, Spotlight, the Dock or the Desktop to start Crimson.
# It runs scripts/run.sh, which starts the server and opens the dashboard in its own Chrome window.
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
APP="/Applications/Crimson.app"
TMP="$(mktemp -d)"

# Keep an older copy instead of deleting it (also the old ~/Applications copy, so there's only one Crimson)
mkdir -p "$HERE/_old"
for OLD in "$APP" "$HOME/Applications/Crimson.app"; do
  if [ -d "$OLD" ]; then
    rm -rf "$HERE/_old/Crimson-previous.app"
    mv "$OLD" "$HERE/_old/Crimson-previous.app"
  fi
done

cat > "$TMP/main.applescript" <<EOF
do shell script "/bin/bash " & quoted form of "$HERE/scripts/run.sh" & " >> " & quoted form of "$HERE/logs/app.log" & " 2>&1 &"
EOF
mkdir -p "$HERE/logs"
osacompile -o "$APP" "$TMP/main.applescript"

"$HERE/.venv/bin/python" "$HERE/scripts/make_icon.py" "$TMP/crimson.icns"
cp "$TMP/crimson.icns" "$APP/Contents/Resources/applet.icns"
rm -f "$APP/Contents/Resources/Assets.car"            # otherwise macOS shows the default script icon
/usr/libexec/PlistBuddy -c "Delete :CFBundleIconName" "$APP/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string com.crimson.app" "$APP/Contents/Info.plist" 2>/dev/null || true
codesign --force --sign - "$APP" 2>/dev/null || true   # re-sign after the icon change
touch "$APP"
rm -rf "$TMP"

# Desktop shortcut
ln -sfn "$APP" "$HOME/Desktop/Crimson"

# Pin it to the Dock (once)
if ! defaults read com.apple.dock persistent-apps 2>/dev/null | grep -q "/Applications/Crimson.app"; then
  defaults write com.apple.dock persistent-apps -array-add \
    "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>file://$APP/</string><key>_CFURLStringType</key><integer>15</integer></dict></dict></dict>"
  killall Dock
fi

# Register it so Spotlight and Launchpad find it straight away
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" 2>/dev/null || true
mdimport "$APP" 2>/dev/null || true
echo "Built $APP"
