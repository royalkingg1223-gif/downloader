#!/bin/bash
set -euo pipefail
app="dist/Media Converter.app"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
if [[ -n "${MACOS_CERT_P12:-}" ]]; then
  cert="$stage/cert.p12"
  keychain="$stage/build.keychain-db"
  password=$(openssl rand -hex 24)
  printf '%s' "$MACOS_CERT_P12" | base64 -D > "$cert"
  security create-keychain -p "$password" "$keychain"
  security unlock-keychain -p "$password" "$keychain"
  security import "$cert" -k "$keychain" -P "$MACOS_CERT_PASSWORD" -T /usr/bin/codesign
  security set-key-partition-list -S apple-tool:,apple: -s -k "$password" "$keychain" >/dev/null
  security list-keychains -d user -s "$keychain" login.keychain-db
  identity=$(security find-identity -v -p codesigning "$keychain" | awk '/Developer ID Application/{print $2;exit}')
  test -n "$identity"
  sign() { codesign --force --options runtime --timestamp --sign "$identity" "$@"; }
  while IFS= read -r -d '' file; do
    if file -b "$file" | grep -q Mach-O; then sign "$file"; fi
  done < <(find "$app" -type f -print0)
  while IFS= read -r -d '' bundle; do sign "$bundle"; done < <(find "$app/Contents" -depth -name '*.framework' -type d -print0)
  sign --entitlements packaging/macos/entitlements.plist "$app"
  codesign --verify --deep --strict "$app"
  ditto -c -k --keepParent "$app" "$stage/notarize.zip"
  xcrun notarytool submit "$stage/notarize.zip" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD" --wait
  xcrun stapler staple "$app"
else
  echo "Unsigned macOS installer (no Developer ID certificate)" >> "${GITHUB_STEP_SUMMARY:-/dev/stdout}"
fi
mkdir "$stage/volume"
ditto "$app" "$stage/volume/Media Converter.app"
ln -s /Applications "$stage/volume/Applications"
mkdir "$stage/volume/.background"
swift packaging/macos/background.swift "$stage/volume/.background/scale-one.png"
volume="Media Converter by Scale One Lab"
hdiutil create -format UDRW -volname "$volume" -srcfolder "$stage/volume" "$stage/layout.dmg"
hdiutil attach -nobrowse -mountpoint "$stage/mount" "$stage/layout.dmg"
osascript - "$volume" <<'APPLE'
on run argv
  tell application "Finder"
    tell disk (item 1 of argv)
      open
      set current view of container window to icon view
      set toolbar visible of container window to false
      set statusbar visible of container window to false
      set bounds of container window to {200, 200, 800, 560}
      set options to icon view options of container window
      set arrangement of options to not arranged
      set icon size of options to 96
      set background picture of options to file ".background:scale-one.png"
      set position of item "Media Converter.app" to {155, 125}
      set position of item "Applications" to {445, 125}
      update without registering applications
      delay 1
      close
    end tell
  end tell
end run
APPLE
hdiutil detach "$stage/mount"
hdiutil convert "$stage/layout.dmg" -format UDZO -o "$1"
if [[ -n "${MACOS_CERT_P12:-}" ]]; then
  sign "$1"
  xcrun notarytool submit "$1" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD" --wait
  xcrun stapler staple "$1"
fi
