#!/bin/bash
# Build a self-contained "Typer Shark.app" from your own Steam copy of
# Typer Shark! Deluxe (Windows) plus a bundled Wine.
#
#   ./build.sh [path/to/steam/game/folder]     (default: ./typershark)
#
# Output: dist/Typer Shark.app  (+ dist/Typer Shark.zip)
# Needs:  Homebrew llvm + lld (to compile the 32-bit steam.dll stub), curl,
#         python3 (a venv with the Unicorn emulator is created in build/),
#         Xcode Command Line Tools, and optionally uv (for the art clean-up).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
SRC_GAME="${1:-$ROOT/typershark}"
BUILD="$ROOT/build"
CACHE="$BUILD/cache"
DIST="$ROOT/dist"
APP="$DIST/Typer Shark.app"

WINE_VERSION="11.0_1"
WINE_URL="https://github.com/Gcenx/macOS_Wine_builds/releases/download/${WINE_VERSION}/wine-stable-${WINE_VERSION}-macos-x64.tar.xz"
WINE_SHA256="b50dc50ec7f41d58b115a6b685d4d1315ba3c797bd3aa0f49213f2703cb82388"

CNC_VERSION="v7.1.0.0"
CNC_URL="https://github.com/FunkyFr3sh/cnc-ddraw/releases/download/${CNC_VERSION}/cnc-ddraw.zip"
CNC_SHA256="0b13ab89a64c9918189b1dadd449ef6ed3cb3b7b19cabd96d8adbd95505bb908"
UNICORN_VERSION="2.1.4"

CLANG="${CLANG:-$(brew --prefix llvm 2>/dev/null)/bin/clang}"
LLD_LINK="${LLD_LINK:-$(brew --prefix lld 2>/dev/null)/bin/lld-link}"

die() { echo "error: $*" >&2; exit 1; }

[ -f "$SRC_GAME/WinTS.exe" ] || die "WinTS.exe not found in $SRC_GAME"
[ -x "$CLANG" ] || die "clang not found; brew install llvm (or set CLANG=)"
[ -x "$LLD_LINK" ] || die "lld-link not found; brew install lld (or set LLD_LINK=)"
mkdir -p "$BUILD" "$CACHE" "$DIST"

echo "==> Building steam.dll stub"
"$CLANG" --target=i686-pc-windows-msvc -O2 -ffreestanding -fno-builtin -fno-stack-protector \
    -c "$ROOT/steam_stub/steam.c" -o "$BUILD/steam.obj"
"$LLD_LINK" /nologo /dll /machine:x86 /nodefaultlib /entry:DllMainCRTStartup \
    /out:"$BUILD/steam.dll" "$BUILD/steam.obj"

echo "==> Unpacking bass.dll"
# The game's audio DLL is PEtite-compressed, and its unpacking stub crashes
# under Wine's WoW64 mode once cnc-ddraw is loaded. tools/unpack_bass emulates
# the stub once here and writes a plain DLL.
if ! "$BUILD/venv/bin/python" -I -c "import unicorn" 2>/dev/null; then
    python3 -m venv "$BUILD/venv"
    "$BUILD/venv/bin/pip" install -q "unicorn==$UNICORN_VERSION"
fi
"$BUILD/venv/bin/python" -I "$ROOT/tools/unpack_bass/unpack.py" "$SRC_GAME/bass.dll" "$BUILD/bass.dll"

fetch() {  # fetch URL SHA256 -> prints cached path
    local file="$CACHE/$3"
    if [ ! -f "$file" ] || ! echo "$2  $file" | shasum -a 256 -c - >/dev/null 2>&1; then
        curl -fL --progress-bar -o "$file.part" "$1" >&2
        mv "$file.part" "$file"
    fi
    echo "$2  $file" | shasum -a 256 -c - >/dev/null || die "checksum mismatch for $1"
    echo "$file"
}

echo "==> Fetching cnc-ddraw $CNC_VERSION"
CNC_ZIP="$(fetch "$CNC_URL" "$CNC_SHA256" "cnc-ddraw-$CNC_VERSION.zip")"
CNC_EXTRACT="$CACHE/cnc-ddraw-$CNC_VERSION"
if [ ! -f "$CNC_EXTRACT/ddraw.dll" ]; then
    rm -rf "$CNC_EXTRACT"; mkdir -p "$CNC_EXTRACT"
    unzip -q "$CNC_ZIP" -d "$CNC_EXTRACT"
fi

echo "==> Fetching Wine $WINE_VERSION"
TARBALL="$(fetch "$WINE_URL" "$WINE_SHA256" "$(basename "$WINE_URL")")"
WINE_EXTRACT="$CACHE/wine-$WINE_VERSION"
if [ ! -x "$WINE_EXTRACT/Wine Stable.app/Contents/Resources/wine/bin/wine" ]; then
    rm -rf "$WINE_EXTRACT"; mkdir -p "$WINE_EXTRACT"
    tar -xJf "$TARBALL" -C "$WINE_EXTRACT"
fi

# Cleaned-up art (tools/remaster): restoration models remove the sprites'
# dithering/banding and the JPEGs' block artifacts, at the original size.
# Needs uv (for a Python that PyTorch supports); results are cached.
# REMASTER=0 skips it, and the app then uses the original art.
ART_OUT=""
if [ "${REMASTER:-1}" != 0 ]; then
    echo "==> Cleaning up the art"
    if ! command -v uv >/dev/null; then
        echo "   uv not found (brew install uv): skipped, the app uses the original art"
    else
        MODELS="$CACHE/models"; mkdir -p "$MODELS"
        MODEL_LIST="
1x-DitherDeleterV3-Smooth 1e98cb5427d16baeb83033c574d1ca4d8dadf05dd043b32c3ba98f75e30f6205 https://drive.usercontent.google.com/download?id=1C6RTSFkBnidfBxBI6HjasgUEIgAzG3l3&export=download&confirm=t
1x-Bandage-Smooth 79fe02644b8927c0a3bc0c73a62af496e56a1d438237d6de31438923242a4749 https://drive.usercontent.google.com/download?id=1Y-dQcOjUnftaAuhTtUoHJktpgRJWg2yQ&export=download&confirm=t
1x-DeJPG-realplksr-otf 3bf4959fbd4b39b8877e73ea97a54d4280755371fe4bd64a2836c707d7fd485b https://github.com/Phhofm/models/releases/download/1xDeJPG_realplksr_otf/1xDeJPG_realplksr_otf.pth"
        while read -r name sha url; do
            [ -n "$name" ] && fetch "$url" "$sha" "models/$name.pth" >/dev/null
        done <<< "$MODEL_LIST"
        ART_KEY="$( { cat "$ROOT/tools/remaster/remaster.py"; echo "$MODEL_LIST";
                     ( cd "$SRC_GAME/images" && find . -type f -print0 | sort -z | xargs -0 shasum -a 1 ); } |
                   shasum -a 1 | cut -c1-16)"
        ART_OUT="$BUILD/art-$ART_KEY"
        if [ ! -f "$ART_OUT/.done" ]; then
            if ! "$BUILD/venv-art/bin/python" -I -c "import torch, spandrel" 2>/dev/null; then
                uv venv -q --allow-existing -p 3.12 "$BUILD/venv-art"
                VIRTUAL_ENV="$BUILD/venv-art" uv pip install -q \
                    torch==2.15.0 spandrel==0.4.2 pillow==13.0.0 numpy==2.5.5
            fi
            rm -rf "$BUILD"/art-*
            "$BUILD/venv-art/bin/python" -I "$ROOT/tools/remaster/remaster.py" \
                "$MODELS" "$SRC_GAME/images" "$ART_OUT"
            touch "$ART_OUT/.done"
        else
            echo "   (cached)"
        fi
    fi
fi

echo "==> Assembling $APP"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
RES="$APP/Contents/Resources"

# Wine, without the Mono (.NET) and Gecko (IE) runtimes the game doesn't use.
rsync -a --exclude 'share/wine/mono' --exclude 'share/wine/gecko' \
    "$WINE_EXTRACT/Wine Stable.app/Contents/Resources/wine/" "$RES/wine/"
# Menu bar name "Typer Shark" instead of "Wine", and Cmd+Q quits.
python3 "$ROOT/tools/patch_wine.py" "$RES/wine"
for f in wine winemac.so; do
    codesign --force --sign - "$RES/wine/lib/wine/x86_64-unix/$f"
done
# Dock name: the Dock shows the loader's file name, so add a copy named
# "Typer Shark" that launcher/appname.c makes Wine use.
cp "$RES/wine/lib/wine/x86_64-unix/wine" "$RES/wine/lib/wine/x86_64-unix/Typer Shark"
xcrun clang -arch x86_64 -mmacosx-version-min=10.15 -dynamiclib -O2 -Wall \
    -install_name @rpath/appname.dylib -o "$RES/appname.dylib" "$ROOT/launcher/appname.c"
codesign --force --sign - "$RES/appname.dylib"

# Game files (without Steam's bookkeeping folder) + the steam.dll stub.
rsync -a --exclude 'steamapps' --exclude 'users' --exclude 'cached_*' \
    --exclude 'popcapgame*.exe' --exclude '.DS_Store' "$SRC_GAME/" "$RES/game/"
cp "$BUILD/steam.dll" "$RES/game/steam.dll"
cp "$BUILD/bass.dll" "$RES/game/bass.dll"
# cnc-ddraw: DirectDraw replacement that scales the game into a resizable
# window / fullscreen with upscaling shaders. Its ddraw.ini is created by the
# launcher from the template, so the user's saved window state survives updates.
cp "$CNC_EXTRACT/ddraw.dll" "$RES/game/ddraw.dll"
rsync -a --exclude 'shader-package.zip' "$CNC_EXTRACT/Shaders/" "$RES/game/Shaders/"
cp "$ROOT/launcher/ddraw.ini" "$RES/ddraw.ini"
cp "$ROOT/third_party/cnc-ddraw-LICENSE.txt" "$RES/game/cnc-ddraw-LICENSE.txt"
# Stamp so the launcher re-syncs the installed copy after a rebuild.
( cd "$RES/game" && find . -type f -print0 | sort -z | xargs -0 shasum -a 1 | shasum -a 1 | cut -c1-16 ) > "$RES/game-version"
# Cleaned-up art: kept apart from the game files; the launcher installs it
# next to the originals unless ART=original is set.
if [ -n "$ART_OUT" ]; then
    mkdir -p "$RES/art"
    cp "$ART_OUT"/*.png "$ART_OUT"/*.tga "$RES/art/"
    echo "$ART_KEY" > "$RES/art-version"
fi

cp "$ROOT/launcher/TyperShark.sh" "$APP/Contents/MacOS/TyperShark"
chmod +x "$APP/Contents/MacOS/TyperShark"

# Icon from the game's own exe.
ICONSET="$BUILD/TyperShark.iconset"
rm -rf "$ICONSET"; mkdir -p "$ICONSET"
python3 -I "$ROOT/tools/extract_icon.py" "$SRC_GAME/WinTS.exe" "$BUILD/TyperShark.ico" >/dev/null
sips -s format png "$BUILD/TyperShark.ico" --out "$BUILD/icon48.png" >/dev/null
for s in 16 32 128 256 512; do
    sips -z $s $s "$BUILD/icon48.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) "$BUILD/icon48.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$RES/TyperShark.icns"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key><string>en</string>
    <key>CFBundleExecutable</key><string>TyperShark</string>
    <key>CFBundleIconFile</key><string>TyperShark</string>
    <key>CFBundleIdentifier</key><string>local.typershark.wine</string>
    <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
    <key>CFBundleName</key><string>Typer Shark</string>
    <key>CFBundleDisplayName</key><string>Typer Shark</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>1.02</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>LSApplicationCategoryType</key><string>public.app-category.educational-games</string>
    <key>LSMinimumSystemVersion</key><string>10.15</string>
    <key>NSHighResolutionCapable</key><false/>
    <key>LSUIElement</key><true/>
</dict>
</plist>
PLIST

echo "==> Ad-hoc signing"
codesign --force --deep --sign - "$APP" 2>/dev/null || echo "   (codesign failed; app still works locally)"

echo "==> Zipping"
rm -f "$DIST/Typer Shark.zip"
( cd "$DIST" && ditto -c -k --keepParent "Typer Shark.app" "Typer Shark.zip" )

du -sh "$APP" "$DIST/Typer Shark.zip"
echo "Done: $APP"
