"""Example: decode one theme's CHR/BG variants and save sprite sheets.

Usage::

    python examples/dump_theme1.py [ORIGINAL_SOFT_DIR] [THEME]

Defaults to ``tlm_test/Original soft`` next to the repository and theme 1.
Each variant is written to ``resources/graphics/theme<T>_<KIND><VARIANT>.png``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from bzfalcom import (
    decode_theme,
    decompress_file,
    palette_from_bytes,
    sheet,
    theme_variants,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOFT = ROOT / "tlm_test" / "Original soft"
OUT = ROOT / "resources" / "graphics"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    soft = Path(args[0]) if args else DEFAULT_SOFT
    theme = int(args[1]) if len(args) > 1 else 1

    if not soft.is_dir():
        print(f"error: not a directory: {soft}", file=sys.stderr)
        return 2

    decoded = decode_theme(soft, theme, tile=16, transparent_index=15)
    found = {k: v for k, v in decoded.items() if v}
    if not found:
        print(f"no theme {theme} .BZ files found under {soft}", file=sys.stderr)
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    for kind, variants in found.items():
        for variant, tiles in variants.items():
            out = OUT / f"theme{theme}_{kind.upper()}{variant}.png"
            sheet(tiles, cols=16).save(out)
            print(f"wrote {out} ({len(tiles)} tiles)")

    # Palette of the first CHR/BG file, handy when picking colours by hand.
    first_kind = None
    for kind, files in theme_variants(soft, theme).items():
        if files:
            first_kind = kind
            palette = palette_from_bytes(decompress_file(files[sorted(files)[0]]))
            print(
                f"{kind.upper()} palette: "
                + " ".join(f"#{r:02X}{g:02X}{b:02X}" for r, g, b in palette)
            )
            break
    if first_kind is None:
        print("no palette available", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
