#!/bin/bash
# Launcher for "Typer Shark.app": runs the bundled Windows game with the
# bundled Wine. Everything that has to be writable (Wine prefix, game folder
# with save data) lives in ~/Library/Application Support/Typer Shark.
set -u

CONTENTS="$(cd "$(dirname "$0")/.." && pwd)"
RES="$CONTENTS/Resources"
DATA="${TYPERSHARK_DATA:-$HOME/Library/Application Support/Typer Shark}"
LOG="$DATA/last-run.log"

export WINEPREFIX="$DATA/prefix"
export WINEDEBUG="${WINEDEBUG:--all}"
# ddraw: use cnc-ddraw from the game folder. mscoree/mshtml: no Mono/Gecko
# install prompts. winemenubuilder: no Launchpad/menu entries.
export WINEDLLOVERRIDES="ddraw=n,b;mscoree,mshtml,winemenubuilder.exe="
export MVK_CONFIG_LOG_LEVEL=0
export PATH="$RES/wine/bin:$PATH"

GAME="$WINEPREFIX/drive_c/Games/Typer Shark Deluxe"
SETTINGS="$DATA/settings.conf"

alert() {
    /usr/bin/osascript -e "display alert \"Typer Shark\" message \"$1\" as critical" >/dev/null 2>&1
}

setting() {  # setting NAME DEFAULT
    local v
    v="$(sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*\([^[:space:]#]*\).*/\1/p" "$SETTINGS" 2>/dev/null | tail -1)"
    echo "${v:-$2}"
}

# Wine on macOS is x86_64 only, so Apple Silicon Macs need Rosetta 2.
if [ "$(/usr/bin/uname -m)" = "arm64" ] && ! /usr/bin/arch -x86_64 /usr/bin/true 2>/dev/null; then
    alert "Rosetta 2 is required. Install it by running this in Terminal:\n\nsoftwareupdate --install-rosetta --agree-to-license"
    exit 1
fi

mkdir -p "$DATA"
exec >"$LOG" 2>&1

# One-time Wine prefix setup.
if [ ! -f "$WINEPREFIX/.typershark-prefix" ]; then
    echo "Creating Wine prefix in $WINEPREFIX"
    wine wineboot --init || { alert "Setting up Wine failed. See $LOG"; exit 1; }
    # Only used if cnc-ddraw is bypassed: wined3d's OpenGL path draws a white
    # window on macOS, its GDI (software) path works.
    wine reg add 'HKCU\Software\Wine\Direct3D' /v renderer /t REG_SZ /d gdi /f
    wineserver --wait
    touch "$WINEPREFIX/.typershark-prefix"
fi

# Earlier versions scaled the window by raising Wine's DPI; cnc-ddraw does the
# scaling now, so make sure the DPI is back at the default.
if [ -f "$WINEPREFIX/.typershark-dpi" ]; then
    wine reg add 'HKCU\Control Panel\Desktop' /v LogPixels /t REG_DWORD /d 96 /f
    rm -f "$WINEPREFIX/.typershark-dpi"
    # ...and drop its SCALE block from settings.conf.
    sed -i '' -e '/^# Window size as a multiple/,/^SCALE=/d' "$SETTINGS" 2>/dev/null
fi

# Install or update the game files. The game writes its save data (users/)
# and caches into its own folder, so it runs from this writable copy; files
# that only exist in the copy (saves, ddraw.ini) are never touched.
BUNDLE_STAMP="$(cat "$RES/game-version" 2>/dev/null)"
if [ ! -f "$GAME/WinTS.exe" ] || [ "$(cat "$GAME/.bundle-version" 2>/dev/null)" != "$BUNDLE_STAMP" ]; then
    echo "Installing game files to $GAME"
    mkdir -p "$GAME"
    /usr/bin/ditto "$RES/game" "$GAME" || { alert "Copying the game files failed. See $LOG"; exit 1; }
    echo "$BUNDLE_STAMP" > "$GAME/.bundle-version"
fi

if [ ! -f "$SETTINGS" ]; then
    cat > "$SETTINGS" <<'EOF'
# Typer Shark settings (applied on the next launch)
EOF
fi
if ! grep -q '^[[:space:]]*FILTER[[:space:]]*=' "$SETTINGS"; then
    cat >> "$SETTINGS" <<'EOF'

# Upscaling filter for the game's 640x480 picture:
#   lanczos   sharp, closest to the original art (default)
#   bicubic   slightly softer
#   fsr       AMD FidelityFX Super Resolution, sharpened edges
#   xbrz      pixel-art smoothing, makes the art look painted
#   bilinear  softest
#   nearest   blocky pixels
#   crt       CRT monitor look
FILTER=lanczos

# Window: drag to resize. Option+Return toggles fullscreen.
# Size, position and fullscreen state are remembered when you quit.
EOF
fi

if ! grep -q '^[[:space:]]*ART[[:space:]]*=' "$SETTINGS"; then
    cat >> "$SETTINGS" <<'EOF'

# Game art:
#   cleaned   sprites without dithering speckle and colour banding,
#             backgrounds without JPEG blocks (default)
#   original  the art exactly as shipped
ART=cleaned
EOF
fi

# Cleaned-up art (built by tools/remaster): files the game prefers over the
# originals with the same name (.png over .gif, .tga over .jpg). The originals
# stay untouched; ART=original removes the overrides again.
ART_MODE="$(setting ART cleaned)"
ART_LIST="$GAME/images/.cleaned-art"
ART_STAMP="$ART_MODE $(cat "$RES/art-version" 2>/dev/null)"
if [ "$(cat "$ART_LIST.stamp" 2>/dev/null)" != "$ART_STAMP" ]; then
    if [ -f "$ART_LIST" ]; then
        ( cd "$GAME/images" && tr '\n' '\0' < "$ART_LIST" | xargs -0 rm -f )
        rm -f "$ART_LIST"
    fi
    if [ "$ART_MODE" != original ] && [ -d "$RES/art" ]; then
        echo "Installing cleaned-up art"
        /usr/bin/ditto "$RES/art" "$GAME/images"
        ls "$RES/art" > "$ART_LIST"
    fi
    echo "$ART_STAMP" > "$ART_LIST.stamp"
fi

# cnc-ddraw config: created once with a window that fits the main screen,
# afterwards cnc-ddraw keeps the window size/position/fullscreen state in it.
INI="$GAME/ddraw.ini"
if [ ! -f "$INI" ]; then
    read -r VIS_W VIS_H < <(/usr/bin/osascript -l JavaScript -e \
        'ObjC.import("AppKit"); var f=$.NSScreen.mainScreen.visibleFrame; f.size.width+" "+f.size.height' 2>/dev/null)
    read -r WIN_W WIN_H < <(/usr/bin/awk -v w="${VIS_W:-1280}" -v h="${VIS_H:-1000}" 'BEGIN {
        s = (w - 16) / 640; t = (h - 40) / 480; if (t < s) s = t;
        s = int(s * 4) / 4; if (s < 1) s = 1; print int(640 * s), int(480 * s) }')
    sed -e "s/^width=.*/width=$WIN_W/" -e "s/^height=.*/height=$WIN_H/" "$RES/ddraw.ini" > "$INI"
fi
case "$(setting FILTER lanczos)" in
    fsr)      SHADER='Shaders\\interpolation\\fsr.glsl' ;;
    xbrz)     SHADER='Shaders\\xbrz\\xbrz-freescale-multipass.glsl' ;;
    bicubic)  SHADER='Shaders\\interpolation\\catmull-rom-bilinear.glsl' ;;
    bilinear) SHADER='Shaders\\interpolation\\bilinear.glsl' ;;
    nearest)  SHADER='Shaders\\nearest-neighbor.glsl' ;;
    crt)      SHADER='Shaders\\crt\\crt-lottes-fast-no-warp-bilinear.glsl' ;;
    *)        SHADER='Shaders\\interpolation\\lanczos2-sharp.glsl' ;;
esac
sed -i '' "s|^shader=.*|shader=$SHADER|" "$INI"
# Older installs: cnc-ddraw locked the pointer to the window (devmode=false).
grep -q '^devmode=' "$INI" || echo 'devmode=true' >> "$INI"
sed -i '' 's/^devmode=.*/devmode=true/' "$INI"

if ! grep -q '^[[:space:]]*RETINA[[:space:]]*=' "$SETTINGS"; then
    cat >> "$SETTINGS" <<'EOF'

# Retina: on draws the game at your display's full resolution, so the picture
# is upscaled in one sharp step instead of being doubled by macOS afterwards.
# Experimental: the pointer is half size and drag-resizing doesn't work.
RETINA=off
EOF
fi

# Wine's Retina mode makes Windows pixels physical pixels, so the window
# size cnc-ddraw keeps in ddraw.ini doubles (or halves) when it's switched.
case "$(setting RETINA off)" in on|yes|y|true|1) RETINA=on ;; *) RETINA=off ;; esac
if [ "$RETINA" != "$(cat "$WINEPREFIX/.typershark-retina" 2>/dev/null || echo off)" ]; then
    echo "Retina mode $RETINA"
    if [ "$RETINA" = on ]; then MODE=y; F=2; else MODE=n; F=0.5; fi
    wine reg add 'HKCU\Software\Wine\Mac Driver' /v RetinaMode /t REG_SZ /d $MODE /f
    /usr/bin/awk -v f=$F 'BEGIN { FS = OFS = "=" }
        /^(width|height|posX|posY)=-?[0-9]+$/ && $2 != -32000 { $2 = int($2 * f) } { print }' \
        "$INI" > "$INI.tmp" && mv "$INI.tmp" "$INI"
    echo "$RETINA" > "$WINEPREFIX/.typershark-retina"
fi

# cnc-ddraw only takes over (and scales) when the game uses its fullscreen
# mode, so always start the game in that mode. The game's own windowed/
# fullscreen option is irrelevant here; Option+Return toggles instead.
wine reg add 'HKLM\Software\PopCap\TyperShark' /v ScreenMode /t REG_DWORD /d 1 /f /reg:32

cd "$GAME" || exit 1
# appname.dylib makes the Dock show "Typer Shark" instead of "wine".
DYLD_INSERT_LIBRARIES="$RES/appname.dylib" wine WinTS.exe "$@"
status=$?
wineserver --wait
exit $status
