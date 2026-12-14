#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_NAME="Movie Hub"
APP_BUNDLE="${ROOT_DIR}/${APP_NAME}.app"
CONTENTS_DIR="${APP_BUNDLE}/Contents"
MACOS_DIR="${CONTENTS_DIR}/MacOS"
RESOURCES_DIR="${CONTENTS_DIR}/Resources"
ICONSET_DIR="${ROOT_DIR}/macos/AppIcon.iconset"
BASE_PNG="${ROOT_DIR}/macos/icon_1024.png"

echo "Building ${APP_NAME}.app for ${ROOT_DIR}..."

rm -rf "${APP_BUNDLE}" "${ICONSET_DIR}" "${BASE_PNG}"
mkdir -p "${MACOS_DIR}" "${RESOURCES_DIR}" "${ICONSET_DIR}"

MODULE_CACHE="/tmp/moviehub_swift_cache"
mkdir -p "${MODULE_CACHE}"

# 1. Generate 1024x1024 icon and .icns iconset
swift -module-cache-path "${MODULE_CACHE}" "${ROOT_DIR}/macos/make_icon.swift" "${BASE_PNG}"

for px in 16 32 128 256 512; do
  sips -z "${px}" "${px}" "${BASE_PNG}" --out "${ICONSET_DIR}/icon_${px}x${px}.png" >/dev/null
  px2=$((px * 2))
  sips -z "${px2}" "${px2}" "${BASE_PNG}" --out "${ICONSET_DIR}/icon_${px}x${px}@2x.png" >/dev/null
done

"${ROOT_DIR}/.venv/bin/python" - "${ICONSET_DIR}" "${RESOURCES_DIR}/AppIcon.icns" <<'PYEOF'
import pathlib, struct, sys

iconset_dir = pathlib.Path(sys.argv[1])
out_icns = pathlib.Path(sys.argv[2])
mapping = [
    (b"ic11", "icon_16x16@2x.png"),
    (b"ic12", "icon_32x32@2x.png"),
    (b"ic07", "icon_128x128.png"),
    (b"ic13", "icon_128x128@2x.png"),
    (b"ic08", "icon_256x256.png"),
    (b"ic14", "icon_256x256@2x.png"),
    (b"ic09", "icon_512x512.png"),
    (b"ic10", "icon_512x512@2x.png"),
]
chunks = bytearray()
for tag, fname in mapping:
    data = (iconset_dir / fname).read_bytes()
    chunks.extend(tag + struct.pack(">I", 8 + len(data)) + data)
out_icns.write_bytes(b"icns" + struct.pack(">I", 8 + len(chunks)) + chunks)
PYEOF
rm -rf "${ICONSET_DIR}" "${BASE_PNG}"

# 2. Write Info.plist with absolute ProjectRoot so the app works even if moved to /Applications
cat > "${CONTENTS_DIR}/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleExecutable</key>
    <string>MovieHub</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleIdentifier</key>
    <string>com.local.moviehub.telegram</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>Movie Hub</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSMinimumSystemVersion</key>
    <string>13.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSAppTransportSecurity</key>
    <dict>
        <key>NSAllowsLocalNetworking</key>
        <true/>
    </dict>
    <key>ProjectRoot</key>
    <string>${ROOT_DIR}</string>
</dict>
</plist>
EOF

# 3. Compile native arm64 Swift binary
swiftc \
  -O \
  -module-cache-path "${MODULE_CACHE}" \
  -framework AppKit \
  -framework WebKit \
  -o "${MACOS_DIR}/MovieHub" \
  "${ROOT_DIR}/macos/MovieHubApp.swift"

# 4. Ad-hoc codesign so macOS launches cleanly locally
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "${APP_BUNDLE}" >/dev/null 2>&1 || true
fi

echo "Built: ${APP_BUNDLE}"
