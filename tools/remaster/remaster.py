#!/usr/bin/env python3
"""Clean up Typer Shark's art at its original size.

Usage: remaster.py MODELS_DIR SRC_IMAGES_DIR OUT_DIR

The game's sprites are 3D renders reduced to 16-64 colour GIFs (dithering
speckle and colour banding), and its backgrounds and buttons are JPEGs
(block artifacts, some at quality 72, including some alpha masks). This runs
1x restoration models over them and writes replacement files that the game
loads instead of the originals:

- colour GIFs -> 1x-DitherDeleterV3-Smooth, then 1x-Bandage-Smooth -> .png
- JPEGs (colour and alpha masks) -> 1x-DeJPG-realplksr-otf -> .tga

PopCap's image loader tries .tga, .jpg, .png, .gif in that order for a name,
so a .png beats the original .gif and a .tga beats the original .jpg. Alpha
masks (_name.gif / _name.jpg) are applied on top as before; GIF masks are
lossless and kept. Sizes never change, so the game's layout is unaffected.
"""
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from spandrel import ModelLoader

# GIFs with this few colours are flat UI art (no dithering to remove).
MIN_COLOURS = 9
# Bitmap fonts are glyph atlases; keep them pixel-exact.
SKIP_WORDS = ("font",)


def device():
    if torch.backends.mps.is_available():
        return torch.device("mps")
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


DEV = device()


def load_model(path):
    return ModelLoader().load_from_file(path).model.eval().to(DEV)


def run(model, rgb):
    """rgb: HxWx3 float32 0..1 -> same, processed in tiles to bound memory."""
    h, w, _ = rgb.shape
    out = np.empty_like(rgb)
    tile, pad = 512, 16
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            y0, x0 = max(y - pad, 0), max(x - pad, 0)
            y1, x1 = min(y + tile + pad, h), min(x + tile + pad, w)
            t = torch.from_numpy(rgb[y0:y1, x0:x1]).permute(2, 0, 1)[None].to(DEV)
            with torch.no_grad():
                r = model(t)[0].permute(1, 2, 0).clamp(0, 1).cpu().numpy()
            out[y:y + tile, x:x + tile] = r[y - y0:y - y0 + min(tile, h - y), x - x0:x - x0 + min(tile, w - x)]
    return out


def bleed(rgb, opaque, steps=12):
    """Spread opaque colours into transparent areas, so the models don't
    smear the (usually black) background into sprite edges."""
    out = rgb.copy()
    filled = opaque.copy()
    for _ in range(steps):
        if filled.all():
            break
        p = np.pad(out * filled[..., None], ((1, 1), (1, 1), (0, 0)))
        pw = np.pad(filled.astype(np.float32), 1)
        s = sum(p[1 + dy:p.shape[0] - 1 + dy, 1 + dx:p.shape[1] - 1 + dx]
                for dy in (-1, 0, 1) for dx in (-1, 0, 1))
        n = sum(pw[1 + dy:pw.shape[0] - 1 + dy, 1 + dx:pw.shape[1] - 1 + dx]
                for dy in (-1, 0, 1) for dx in (-1, 0, 1))
        new = ~filled & (n > 0)
        out[new] = s[new] / n[new, None]
        filled |= new
    return out


def mask_for(src, path, size):
    """The game's alpha mask for an image: _name.gif or _name.jpg (ignored
    if its size doesn't match, as for overhand.gif)."""
    for ext in (".gif", ".jpg", ".GIF", ".JPG"):
        m = src / f"_{path.stem}{ext}"
        if m.exists():
            mask = Image.open(m)
            return np.asarray(mask.convert("L")) > 127 if mask.size == size else None
    return None


def to_u8(a):
    return (a * 255 + 0.5).clip(0, 255).astype(np.uint8)


def main():
    models, src, out = map(Path, sys.argv[1:4])
    out.mkdir(parents=True, exist_ok=True)
    dedither = load_model(models / "1x-DitherDeleterV3-Smooth.pth")
    deband = load_model(models / "1x-Bandage-Smooth.pth")
    dejpg = load_model(models / "1x-DeJPG-realplksr-otf.pth")

    done = skipped = 0
    for path in sorted(src.iterdir()):
        ext = path.suffix.lower()
        if ext not in (".gif", ".jpg") or any(w in path.name.lower() for w in SKIP_WORDS):
            continue
        is_mask = path.name.startswith("_")
        if ext == ".gif" and is_mask:
            continue  # lossless already

        img = Image.open(path)
        if ext == ".gif":
            if len(img.convert("RGB").getcolors(1 << 16) or ()) < MIN_COLOURS:
                skipped += 1
                continue
            rgba = np.asarray(img.convert("RGBA"), dtype=np.float32) / 255
            rgb, alpha = rgba[..., :3], rgba[..., 3]
            has_alpha = (alpha < 1).any()
            opaque = mask_for(src, path, img.size)
            if opaque is None:
                opaque = alpha > 0.5
            res = run(deband, run(dedither, bleed(rgb, opaque)))
            if has_alpha:  # GIF transparency (no mask file): keep it
                res = np.dstack([res, alpha])
            Image.fromarray(to_u8(res)).save(out / f"{path.stem}.png")
        else:
            rgb = np.asarray(img.convert("RGB"), dtype=np.float32) / 255
            if is_mask:
                res = run(dejpg, rgb).mean(axis=2, keepdims=True).repeat(3, axis=2)
            else:
                opaque = mask_for(src, path, img.size)
                res = run(dejpg, bleed(rgb, opaque) if opaque is not None else rgb)
            # 32-bit uncompressed TGA, the variant the game's loader reads
            rgba = np.dstack([to_u8(res), np.full(res.shape[:2], 255, np.uint8)])
            Image.fromarray(rgba, "RGBA").save(out / f"{path.stem}.tga", orientation=1)  # top-down: the loader rejects bottom-up
        done += 1
    print(f"   {done} images cleaned up, {skipped} flat ones kept ({DEV.type})")


if __name__ == "__main__":
    main()
