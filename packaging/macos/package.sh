#!/bin/bash
set -euo pipefail
app="dist/Media Converter.app"
stage=$(mktemp -d)
mount_dev=""
cleanup() {
  if [[ -n "$mount_dev" ]]; then
    hdiutil detach "$mount_dev" -force >/dev/null 2>&1 || true
  fi
  rm -rf "$stage"
}
trap cleanup EXIT
# hdiutil on CI runners fails at random with "Resource busy" (exit 16) while
# Spotlight/XProtect scan a fresh image; a short wait and retry clears it.
hdi() {
  local try
  for try in 1 2 3 4 5; do
    hdiutil "$@" && return 0
    echo "hdiutil $1 failed (attempt $try), retrying" >&2
    sleep $((try * 3))
  done
  hdiutil "$@"
}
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
hdi create -ov -fs HFS+ -format UDRW -volname "$volume" -srcfolder "$stage/volume" "$stage/layout.dmg"
attach_out=$(hdi attach -readwrite -noverify -noautoopen "$stage/layout.dmg")
mount_dev=$(printf '%s\n' "$attach_out" | awk '/^\/dev\//{print $1; exit}')
mount_point=$(printf '%s\n' "$attach_out" | awk -F'\t' '/\/Volumes\//{sub(/^[[:space:]]+|[[:space:]]+$/, "", $NF); print $NF; exit}')
vol_name=${mount_point##*/}
if [[ -n "$vol_name" && -d "$mount_point" ]]; then
  osascript - "$vol_name" <<'APPLE' || echo "Finder DMG layout skipped (headless runner)"
on run argv
  with timeout of 15 seconds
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
  end timeout
end run
APPLE
fi
sync
hdi detach "$mount_dev" || hdiutil detach "$mount_dev" -force
mount_dev=""
hdi convert "$stage/layout.dmg" -ov -format UDZO -o "$1"
if [[ -n "${MACOS_CERT_P12:-}" ]]; then
  sign "$1"
  xcrun notarytool submit "$1" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD" --wait
  xcrun stapler staple "$1"
fi
