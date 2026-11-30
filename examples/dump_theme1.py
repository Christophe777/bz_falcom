"""Example: decode theme 1 graphics and save sprite sheets."""

from __future__ import annotations

from pathlib import Path

from bzfalcom import decode_file, sheet

BASE = Path(__file__).resolve().parents[1] / "resources" / "graphics"
BASE.mkdir(parents=True, exist_ok=True)

for theme, path in [
    (1, "tlm_test/Original soft/BG/B_010M.BZ"),
    (1, "tlm_test/Original soft/CHR/C_010M.BZ"),
]:
    # Adjust the path to wherever your original soft lives.
    import os

    full = Path(path)
    if not full.exists():
        print(f"skip {path}: not found")
        continue

    tiles = decode_file(str(full), tile=16, transparent_index=15)
    img = sheet(tiles, cols=16)
    out = BASE / f"theme{theme}_{full.stem}.png"
    img.save(out)
    print(f"wrote {out} ({len(tiles)} tiles)")
