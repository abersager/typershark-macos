#!/usr/bin/env python3
"""Make the bundled Wine behave like a Mac app named "Typer Shark".

Usage: patch_wine.py WINE_DIR   (the folder containing bin/ and lib/)

1. Wine's loader (lib/wine/x86_64-unix/wine) embeds an Info.plist whose
   CFBundleName ("Wine") is what macOS shows as the app name in the menu bar
   and in the app menu's Hide/Quit items. Rewrite it as "Typer Shark".
2. Wine's mac driver (winemac.so) binds its Quit menu item to Cmd+Option+Q so
   that plain Cmd+Q reaches Windows programs as a key press. This game has no
   use for it, so bind Quit to Cmd+Q. Quitting that way sends the game
   WM_QUERYENDSESSION/WM_ENDSESSION, which it handles by shutting down
   cleanly, the same as Quit in the menu.

The byte offsets are specific to the pinned Wine build; anything unexpected
aborts the build instead of patching blindly. Re-run on an already patched
tree is a no-op. The caller re-signs the changed binaries.
"""
import re
import sys
from pathlib import Path

APP_NAME = "Typer Shark"
BUNDLE_ID = "local.typershark.game"

# winemac.so (Wine 11.0, Gcenx build): "movl $mask, %edx" right after the
# Quit item's -[NSMenu addItemWithTitle:action:keyEquivalent:] call.
QUIT_MASK_OFFSET = 0x4B3D
QUIT_MASK_ORIG = bytes.fromhex("ba00001800")  # Command | Option
QUIT_MASK_NEW = bytes.fromhex("ba00001000")   # Command


def patch_quit_key(path: Path) -> str:
    data = bytearray(path.read_bytes())
    cur = bytes(data[QUIT_MASK_OFFSET:QUIT_MASK_OFFSET + 5])
    if cur == QUIT_MASK_NEW:
        return "already patched"
    if cur != QUIT_MASK_ORIG:
        sys.exit(f"{path}: unexpected bytes {cur.hex()} at {QUIT_MASK_OFFSET:#x}; "
                 "Wine version changed? Update tools/patch_wine.py")
    data[QUIT_MASK_OFFSET:QUIT_MASK_OFFSET + 5] = QUIT_MASK_NEW
    path.write_bytes(data)
    return "Quit is now Cmd+Q"


def patch_app_name(path: Path) -> str:
    data = bytearray(path.read_bytes())
    start = data.find(b"<?xml")
    end = data.find(b"</plist>", start)
    if start < 0 or end < 0 or data.find(b"<?xml", start + 1) >= 0:
        sys.exit(f"{path}: embedded Info.plist not found")
    end += len(b"</plist>")
    while data[end:end + 1] in (b"\n", b" "):  # keep the section size
        end += 1
    size = end - start
    plist = data[start:end].decode().rstrip()
    plist = re.sub(r"(<key>CFBundleName</key>\s*<string>)[^<]*", rf"\g<1>{APP_NAME}", plist)
    plist = re.sub(r"(<key>CFBundleIdentifier</key>\s*<string>)[^<]*", rf"\g<1>{BUNDLE_ID}", plist)
    # Drop indentation so the longer name fits in the fixed-size section.
    new = re.sub(r"\n\s+", "\n", plist).encode()
    if len(new) > size:
        sys.exit(f"{path}: patched Info.plist too large ({len(new)} > {size})")
    # Whitespace after the root element is valid XML.
    data[start:start + size] = new + b"\n" * (size - len(new))
    path.write_bytes(data)
    return f'app name "{APP_NAME}"'


def main() -> None:
    wine = Path(sys.argv[1])
    unix = wine / "lib/wine/x86_64-unix"
    print(f"   winemac.so: {patch_quit_key(unix / 'winemac.so')}")
    print(f"   wine loader: {patch_app_name(unix / 'wine')}")


if __name__ == "__main__":
    main()
