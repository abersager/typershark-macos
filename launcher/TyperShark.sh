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
export WINEDLLOVERRIDES="mscoree,mshtml,winemenubuilder.exe="  # no Mono/Gecko prompts, no menu entries
export MVK_CONFIG_LOG_LEVEL=0
export PATH="$RES/wine/bin:$PATH"

GAME="$WINEPREFIX/drive_c/Games/Typer Shark Deluxe"

alert() {
    /usr/bin/osascript -e "display alert \"Typer Shark\" message \"$1\" as critical" >/dev/null 2>&1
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
    # The game is 2D DirectDraw; wined3d's OpenGL path draws only a white
    # window on macOS, the GDI (software) path works.
    wine reg add 'HKCU\Software\Wine\Direct3D' /v renderer /t REG_SZ /d gdi /f
    wineserver --wait
    touch "$WINEPREFIX/.typershark-prefix"
fi

# Install or update the game files. The game writes its save data (users/)
# and caches into its own folder, so it runs from this writable copy; files
# that only exist in the copy (saves) are never touched.
BUNDLE_STAMP="$(cat "$RES/game-version" 2>/dev/null)"
if [ ! -f "$GAME/WinTS.exe" ] || [ "$(cat "$GAME/.bundle-version" 2>/dev/null)" != "$BUNDLE_STAMP" ]; then
    echo "Installing game files to $GAME"
    mkdir -p "$GAME"
    /usr/bin/ditto "$RES/game" "$GAME" || { alert "Copying the game files failed. See $LOG"; exit 1; }
    echo "$BUNDLE_STAMP" > "$GAME/.bundle-version"
fi

# Window scaling. The game renders at a fixed 640x480; Wine (10+) scales
# windows of non-DPI-aware programs when the system DPI is above 96, so the
# DPI setting doubles as a window-size multiplier (with smooth filtering).
SETTINGS="$DATA/settings.conf"
if [ ! -f "$SETTINGS" ]; then
    cat > "$SETTINGS" <<'EOF'
# Typer Shark settings (applied on the next launch)

# Window size as a multiple of the game's native 640x480.
#   auto = largest size that fits the main screen
#   or a number such as 1, 1.5, 2, 2.5, 3
SCALE=auto
EOF
fi
SCALE="$(sed -n 's/^[[:space:]]*SCALE[[:space:]]*=[[:space:]]*\([0-9.a-zA-Z]*\).*/\1/p' "$SETTINGS" | tail -1)"
if ! [[ "$SCALE" =~ ^[0-9]+(\.[0-9]+)?$ ]]; then
    # auto: fit 640x480 plus a title bar into the visible area of the main screen
    read -r VIS_W VIS_H < <(/usr/bin/osascript -l JavaScript -e \
        'ObjC.import("AppKit"); var f=$.NSScreen.mainScreen.visibleFrame; f.size.width+" "+f.size.height' 2>/dev/null)
    SCALE="$(/usr/bin/awk -v w="${VIS_W:-640}" -v h="${VIS_H:-508}" 'BEGIN {
        s = (w - 16) / 640; t = (h - 40) / 480; if (t < s) s = t;
        s = int(s * 4) / 4; if (s < 1) s = 1; print s }')"
fi
DPI="$(/usr/bin/awk -v s="$SCALE" 'BEGIN { d = int(96 * s + 0.5); if (d < 96) d = 96; if (d > 480) d = 480; print d }')"
if [ "$(cat "$WINEPREFIX/.typershark-dpi" 2>/dev/null)" != "$DPI" ]; then
    echo "Setting scale $SCALE (DPI $DPI)"
    wine reg add 'HKCU\Control Panel\Desktop' /v LogPixels /t REG_DWORD /d "$DPI" /f
    wineserver --wait
    echo "$DPI" > "$WINEPREFIX/.typershark-dpi"
fi

cd "$GAME" || exit 1
wine WinTS.exe "$@"
status=$?
wineserver --wait
exit $status
