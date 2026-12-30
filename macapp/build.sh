#!/bin/sh
# Builds "WhatsApp Radar.app" (the board in its own window) into ~/Applications, or the folder given as $1.
# Needs only the Xcode command line tools. The app shows the page of the background service
# (python3 -m radar install); it reads nothing itself.
set -e
here=$(cd "$(dirname "$0")" && pwd)
target="${1:-$HOME/Applications}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
app="$work/WhatsApp Radar.app"
res="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$res" "$work/icon.iconset" "$target"

sips -s format png "$here/../assets/icon.svg" --out "$work/icon.png" >/dev/null
for s in 16 32 128 256 512; do
  sips -z $s $s "$work/icon.png" --out "$work/icon.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$work/icon.png" --out "$work/icon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$work/icon.iconset" -o "$res/icon.icns"

cat > "$app/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>WhatsApp Radar</string>
  <key>CFBundleIdentifier</key><string>local.whatsapp-radar.window</string>
  <key>CFBundleExecutable</key><string>WhatsAppRadar</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
P

xcrun swiftc -O -swift-version 5 "$here/main.swift" -o "$app/Contents/MacOS/WhatsAppRadar"
codesign --force --sign - "$app"
rm -rf "$target/WhatsApp Radar.app"
mv "$app" "$target/"
echo "Built $target/WhatsApp Radar.app"
