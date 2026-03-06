#!/bin/bash
# Alabama Cost of Living Calculator — macOS Build Script
#
# Run this script on a Mac:
#   chmod +x build_mac.sh
#   ./build_mac.sh
#
# Requirements:
#   pip install pyinstaller matplotlib
#   Xcode Command Line Tools: xcode-select --install

set -e

echo "============================================================"
echo "  Alabama Cost of Living Calculator - macOS Build"
echo "============================================================"
echo

# Check PyInstaller
if ! command -v pyinstaller &> /dev/null; then
    echo "ERROR: PyInstaller not found."
    echo "Run: pip install pyinstaller"
    exit 1
fi

# Clean previous build
rm -rf build dist

echo "Building .app bundle..."
echo

pyinstaller \
    --onedir \
    --windowed \
    --name "AL Cost of Living" \
    --add-data "BCDlogo.png:." \
    --add-data "data/expenses_al_counties.json:data" \
    --add-data "data/household_scenarios.json:data" \
    --add-data "data/zhvi_al_history.json:data" \
    --hidden-import matplotlib \
    --hidden-import matplotlib.backends.backend_tkagg \
    --collect-submodules matplotlib \
    app.py

echo
echo "============================================================"
echo "  Build complete!"
echo "  App bundle: dist/AL Cost of Living.app"
echo "============================================================"
echo

# ── AD-HOC SIGNING (runs automatically) ──────────────────────────────────────
# Signs the app with a local key — no Apple Developer account required.
# Prevents some macOS complaints and is good practice for any distribution.
echo "Applying ad-hoc signature..."
codesign --sign - --deep --force "dist/AL Cost of Living.app"
echo "Ad-hoc signing complete."
echo

# ── OPTIONAL: CREATE DMG ─────────────────────────────────────────────────────
# Uncomment to package the .app into a distributable DMG.
# Recipients open the DMG and drag the app to their Applications folder.
#
# hdiutil create \
#     -volname "AL Cost of Living" \
#     -srcfolder "dist/AL Cost of Living.app" \
#     -ov -format UDZO \
#     "dist/AL_Cost_of_Living.dmg"
# echo "DMG created: dist/AL_Cost_of_Living.dmg"

# ── OPTIONAL: DEVELOPER ID SIGNING + NOTARIZATION ────────────────────────────
# Only needed for zero-warning distribution to strangers (public download page,
# large org deployment, etc.). For direct distribution to a known audience,
# the ad-hoc signature above plus the one-time "Open Anyway" step in
# System Settings → Privacy & Security is sufficient.
#
# Prerequisites:
#   - Developer ID Application certificate installed in your keychain
#   - App-specific password from appleid.apple.com → Security → App-Specific Passwords
#
# Find your certificate name:
#   security find-identity -v -p codesigning
#
# Uncomment and fill in to sign + notarize:
#
# DEVELOPER_ID="Developer ID Application: Your Name (XXXXXXXXXX)"
# APPLE_ID="your@apple.com"
# TEAM_ID="XXXXXXXXXX"
# APP_PASSWORD="xxxx-xxxx-xxxx-xxxx"
#
# cat > /tmp/entitlements.plist << 'EOF'
# <?xml version="1.0" encoding="UTF-8"?>
# <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
# <plist version="1.0">
# <dict>
#     <key>com.apple.security.cs.disable-library-validation</key>
#     <true/>
# </dict>
# </plist>
# EOF
#
# codesign --deep --force --verify --verbose \
#     --sign "$DEVELOPER_ID" \
#     --options runtime \
#     --entitlements /tmp/entitlements.plist \
#     "dist/AL Cost of Living.app"
#
# ditto -c -k --keepParent \
#     "dist/AL Cost of Living.app" \
#     "dist/AL Cost of Living.zip"
#
# xcrun notarytool submit "dist/AL Cost of Living.zip" \
#     --apple-id "$APPLE_ID" \
#     --team-id "$TEAM_ID" \
#     --password "$APP_PASSWORD" \
#     --wait
#
# xcrun stapler staple "dist/AL Cost of Living.app"
# echo "Notarization complete."

echo "To distribute:"
echo "  - Share dist/AL Cost of Living.app directly, or"
echo "  - Uncomment the DMG block above to create a .dmg installer."
echo
echo "Recipients opening a downloaded copy for the first time:"
echo "  System Settings → Privacy & Security → Open Anyway"
echo "  (one-time step per machine)"
