#!/bin/bash
# Builds ~/Applications/Crimson.app: double-click it (or find it in Spotlight/Launchpad) to start Crimson.
# It runs scripts/run.sh, which starts the server and opens the dashboard in its own Chrome window.
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/Applications/Crimson.app"
TMP="$(mktemp -d)"

# Keep an older copy instead of deleting it
if [ -d "$APP" ]; then
  mkdir -p "$HERE/_old"
  rm -rf "$HERE/_old/Crimson-previous.app"
  mv "$APP" "$HERE/_old/Crimson-previous.app"
fi

cat > "$TMP/main.applescript" <<EOF
do shell script "/bin/bash " & quoted form of "$HERE/scripts/run.sh" & " >> " & quoted form of "$HERE/logs/app.log" & " 2>&1 &"
EOF
mkdir -p "$HERE/logs" "$HOME/Applications"
osacompile -o "$APP" "$TMP/main.applescript"

"$HERE/.venv/bin/python" "$HERE/scripts/make_icon.py" "$TMP/crimson.icns"
cp "$TMP/crimson.icns" "$APP/Contents/Resources/applet.icns"
rm -f "$APP/Contents/Resources/Assets.car"            # otherwise macOS shows the default script icon
/usr/libexec/PlistBuddy -c "Delete :CFBundleIconName" "$APP/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string com.crimson.app" "$APP/Contents/Info.plist" 2>/dev/null || true
codesign --force --sign - "$APP" 2>/dev/null || true   # re-sign after the icon change
touch "$APP"
rm -rf "$TMP"
echo "Built $APP"
