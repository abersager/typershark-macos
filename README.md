# Typer Shark! Deluxe for macOS

Builds a self-contained `Typer Shark.app` from **your own Steam copy** of the
Windows game *Typer Shark! Deluxe* (Steam app 3450). Wine is bundled inside the app,
so the target Mac doesn't need Wine, Homebrew, CrossOver or Steam installed.

This repo contains no game files. Use it only with a copy you own, and don't
redistribute the built app.

## Build

1. In Steam (on any machine), download Typer Shark! Deluxe and copy its install
   folder (the one containing `WinTS.exe`) to `./typershark`.
2. Install the toolchain for the small `steam.dll` stub: `brew install llvm lld`
3. Run `./build.sh` (or `./build.sh /path/to/game/folder`).

The output is `dist/Typer Shark.app`: about 385 MB, or about 128 MB as `dist/Typer Shark.zip`.
The build downloads a pinned, checksum-verified
[Gcenx macOS Wine](https://github.com/Gcenx/macOS_Wine_builds) build (11.0 stable)
once and caches it in `build/cache`.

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

## Window size

The game renders at a fixed 640×480. By default the app scales the window to the
largest size that fits your main screen, with smooth (bilinear) filtering. To pick
a size yourself, edit `~/Library/Application Support/Typer Shark/settings.conf`:

```
SCALE=auto      # or 1, 1.5, 2, 2.5, 3 ...
```

This uses Wine's built-in DPI scaling for old programs. The window can't be
resized by dragging, and the game's own "Full Screen" option is not supported:
macOS can't switch to 640×480, so the game stays windowed.

## How it works

| Problem | Fix |
|---|---|
| Windows-only `.exe` | Bundled Wine 11 (x86_64, runs 32-bit code in WoW64 mode). |
| `WinTS.exe` requires Steam's legacy Steam2 `steam.dll` and exits with "Unable to load Steam.dll" | [`steam_stub/steam.c`](steam_stub/steam.c), a 2.5 KB 32-bit DLL that implements the four calls the game makes (`SteamStartup`, `SteamSetUser`, `SteamBlockingCall`, `SteamIsAppSubscribed`) and reports the app as owned. |
| Blank white window (wined3d OpenGL framebuffer errors on macOS) | The launcher sets Wine's Direct3D renderer to `gdi` (software), which is fine for this 640×480 DirectDraw game. |
| 640×480 is tiny on modern screens | The launcher raises Wine's system DPI (`LogPixels`), which makes Wine scale the window of this DPI-unaware game. |
| The game writes saves and caches into its own folder | The app keeps a read-only copy of the game and installs a writable copy into the Wine prefix. A content hash re-syncs that copy after a rebuild without touching saves. |

Files:

- [`build.sh`](build.sh): builds the stub, fetches Wine, and assembles, signs and zips the app
- [`launcher/TyperShark.sh`](launcher/TyperShark.sh): the app's executable (prefix setup, game install, launch)
- [`steam_stub/steam.c`](steam_stub/steam.c): the Steam2 API stub
- [`tools/extract_icon.py`](tools/extract_icon.py): pulls the icon out of `WinTS.exe`
