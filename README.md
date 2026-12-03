# Typer Shark! Deluxe for macOS

Builds a self-contained `Typer Shark.app` from **your own Steam copy** of the
Windows game *Typer Shark! Deluxe* (Steam app 3450). Wine is bundled inside the app,
so the target Mac doesn't need Wine, Homebrew, CrossOver or Steam installed.

This repo contains no game files. Use it only with a copy you own, and don't
redistribute the built app.

## Build

1. In Steam (on any machine), download Typer Shark! Deluxe and copy its install
   folder (the one containing `WinTS.exe`) to `./typershark`.
2. Install the toolchain: Xcode or the Command Line Tools (`xcode-select --install`),
   `brew install llvm lld` (for the small `steam.dll` stub), and
   Python 3. The build sets up a venv in `build/venv` with [Unicorn](https://pypi.org/project/unicorn/)
   to unpack `bass.dll`.
3. Run `./build.sh` (or `./build.sh /path/to/game/folder`).

The output is `dist/Typer Shark.app`: about 385 MB, or about 128 MB as `dist/Typer Shark.zip`.
The build downloads a pinned, checksum-verified
[Gcenx macOS Wine](https://github.com/Gcenx/macOS_Wine_builds) build (11.0 stable)
and cnc-ddraw release once, and caches them in `build/cache`.

## Run

Double-click `Typer Shark.app`. The first launch takes about 10 seconds while the
Wine prefix is set up.

- Requirements: macOS 10.15 or later. On Apple Silicon you also need Rosetta 2
  (`softwareupdate --install-rosetta`); the app tells you if it's missing.
- If you copy the app to another Mac via download or AirDrop, Gatekeeper may say
  it's damaged or unverified, because the app is only ad-hoc signed. Run
  `xattr -dr com.apple.quarantine "/Applications/Typer Shark.app"` once to fix that.
- Saves and state are kept in `~/Library/Application Support/Typer Shark/`. Player profiles are in
  `prefix/drive_c/Games/Typer Shark Deluxe/users/`, and the log of the last run
  is `last-run.log`. Delete the folder to reset everything. Rebuilding or replacing the app
  keeps your saves.

## Window, fullscreen and upscaling

The game renders at a fixed 640×480. The app shows it through
[cnc-ddraw](https://github.com/FunkyFr3sh/cnc-ddraw), which scales that picture with
an OpenGL shader:

- The first window is the largest size that fits your main screen. Drag its edges to resize it.
- **Option+Return** switches between the window and fullscreen. **⌘Q** quits.
- Window size, position and fullscreen state are remembered when you quit
  (in `prefix/drive_c/Games/Typer Shark Deluxe/ddraw.ini`).
- The game's own "Full Screen" checkbox has no effect.

To change the upscaling filter, edit
`~/Library/Application Support/Typer Shark/settings.conf`. The change applies on the next launch:

```
FILTER=lanczos   # lanczos (default), bicubic, fsr, xbrz, bilinear, nearest, crt
```

`lanczos` is sharp and stays closest to the original art. `bicubic` is a little softer.
`xbrz` is meant for pixel art and makes the game's painted graphics look waxy.

## How it works

| Problem | Fix |
|---|---|
| Windows-only `.exe` | Bundled Wine 11 (x86_64, runs 32-bit code in WoW64 mode). |
| `WinTS.exe` requires Steam's legacy Steam2 `steam.dll` and exits with "Unable to load Steam.dll" | [`steam_stub/steam.c`](steam_stub/steam.c), a 2.5 KB 32-bit DLL that implements the four calls the game makes (`SteamStartup`, `SteamSetUser`, `SteamBlockingCall`, `SteamIsAppSubscribed`) and reports the app as owned. |
| Blank white window (wined3d OpenGL framebuffer errors on macOS) | The launcher sets Wine's Direct3D renderer to `gdi` (software), which is fine for this 640×480 DirectDraw game. |
| 640×480 is tiny on modern screens, and macOS can't switch to 640×480 for the game's fullscreen mode | Bundled [cnc-ddraw](https://github.com/FunkyFr3sh/cnc-ddraw) (MIT) replaces DirectDraw: the launcher starts the game in fullscreen mode, and cnc-ddraw presents it in a resizable window or borderless fullscreen, upscaled with a GLSL shader. |
| With cnc-ddraw loaded, the game crashes in `bass.dll` (the audio library is packed with PEtite, and the unpacker's `VirtualProtect` call crashes under Wine's WoW64) | [`tools/unpack_bass/unpack.py`](tools/unpack_bass/unpack.py) runs the unpacker in the [Unicorn](https://www.unicorn-engine.org/) CPU emulator at build time and rebuilds `bass.dll` as a plain, unpacked DLL with a normal import table. |
| Wine's process shows up as "Wine" in the menu bar, and Wine binds Quit to ⌥⌘Q so that ⌘Q reaches Windows programs | [`tools/patch_wine.py`](tools/patch_wine.py) renames the app in the Info.plist embedded in Wine's loader and changes the Quit shortcut in the mac driver to ⌘Q. Quitting that way lets the game shut down cleanly. The build re-signs both binaries. The Dock ignores that Info.plist and shows the loader's file name, `wine`. So the build adds a copy of the loader named `Typer Shark`, and [`launcher/appname.c`](launcher/appname.c), a small library the launcher injects into Wine, intercepts the `execv` call Wine uses to start its loader and runs the copy instead. |
| The game writes saves and caches into its own folder | The app keeps a read-only copy of the game and installs a writable copy into the Wine prefix. A content hash re-syncs that copy after a rebuild without touching saves. |

Files:

- [`build.sh`](build.sh): builds the stub, fetches Wine, and assembles, signs and zips the app
- [`launcher/TyperShark.sh`](launcher/TyperShark.sh): the app's executable (prefix setup, game install, launch)
- [`steam_stub/steam.c`](steam_stub/steam.c): the Steam2 API stub
- [`tools/extract_icon.py`](tools/extract_icon.py): pulls the icon out of `WinTS.exe`
- [`tools/patch_wine.py`](tools/patch_wine.py): app name and ⌘Q for the bundled Wine
- [`tools/unpack_bass/unpack.py`](tools/unpack_bass/unpack.py): unpacks `bass.dll` by emulation
- [`launcher/ddraw.ini`](launcher/ddraw.ini): the cnc-ddraw settings template
