"""Command-line entry point: ``python -m bzfalcom FILE [TILE]``.

Two modes:

* ``sheet`` (default): decode a .BZ file and save a sprite-sheet PNG.
* ``sprite``: decode a .BZ file, assemble 4 tiles into one sprite, save PNG.
* ``discover``: scan a directory for theme variants and print a summary.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .codec import decompress_file
from .graphics import (
    assemble_sprite,
    cell_code_to_tile,
    decode_tiles,
    sheet,
    theme_variants,
)


def _cmd_sheet(args: argparse.Namespace) -> int:
    try:
        tiles = decode_tiles(
            decompress_file(args.file),
            tile=args.tile,
            transparent_index=args.transparent,
        )
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc.filename}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    image = sheet(tiles, cols=args.cols)
    image.save(args.output)
    print(f"wrote {args.output} ({len(tiles)} tiles, {args.cols} cols)")
    return 0


def _cmd_sprite(args: argparse.Namespace) -> int:
    try:
        tiles = decode_tiles(
            decompress_file(args.file),
            tile=args.tile,
            transparent_index=args.transparent,
        )
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc.filename}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    try:
        sprite = assemble_sprite(
            tiles,
            args.tl,
            args.tr,
            args.bl,
            args.br,
            scale=args.scale,
        )
    except IndexError as exc:
        print(f"error: tile index out of range: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    sprite.save(args.output)
    print(
        f"wrote {args.output} (sprite {args.tl}/{args.tr}/{args.bl}/{args.br}, "
        f"{sprite.size[0]}x{sprite.size[1]})"
    )
    return 0


def _cmd_discover(args: argparse.Namespace) -> int:
    d = Path(args.directory)
    for theme in range(1, args.theme_max + 1):
        found = theme_variants(d, theme)
        if not found["chr"] and not found["bg"]:
            continue
        print(f"Theme {theme}:")
        for kind in ("chr", "bg"):
            if found[kind]:
                variants = ", ".join(
                    f"{v}={Path(p).name}" for v, p in sorted(found[kind].items())
                )
                print(f"  {kind.upper()}: {variants}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bzfalcom",
        description="Decode Falcom .BZ graphics files.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # --- sheet ---
    p_sheet = sub.add_parser("sheet", help="decode .BZ → sprite-sheet PNG")
    p_sheet.add_argument("file", help="path to a .BZ file")
    p_sheet.add_argument("-o", "--output", default="out.png", help="output PNG path")
    p_sheet.add_argument(
        "-t", "--tile", type=int, default=16,
        help="tile size in pixels (8, 16, or 32; default 16)",
    )
    p_sheet.add_argument(
        "--cols", type=int, default=16,
        help="columns in the sprite sheet (default 16)",
    )
    p_sheet.add_argument(
        "--transparent", type=int, default=15,
        help="palette index treated as transparent (default 15)",
    )
    p_sheet.set_defaults(func=_cmd_sheet)

    # --- sprite ---
    p_sprite = sub.add_parser("sprite", help="assemble 4 tiles → sprite PNG")
    p_sprite.add_argument("file", help="path to a .BZ file")
    p_sprite.add_argument("-o", "--output", default="sprite.png", help="output PNG path")
    p_sprite.add_argument(
        "-t", "--tile", type=int, default=16,
        help="tile size in pixels (8, 16, or 32; default 16)",
    )
    p_sprite.add_argument(
        "--tl", type=int, required=True, help="top-left tile index"
    )
    p_sprite.add_argument(
        "--tr", type=int, required=True, help="top-right tile index"
    )
    p_sprite.add_argument(
        "--bl", type=int, required=True, help="bottom-left tile index"
    )
    p_sprite.add_argument(
        "--br", type=int, required=True, help="bottom-right tile index"
    )
    p_sprite.add_argument(
        "--scale", type=int, default=1, help="integer upscale factor (default 1)"
    )
    p_sprite.add_argument(
        "--transparent", type=int, default=15,
        help="palette index treated as transparent (default 15)",
    )
    p_sprite.set_defaults(func=_cmd_sprite)

    # --- discover ---
    p_disc = sub.add_parser(
        "discover", help="scan directory for theme variants"
    )
    p_disc.add_argument("directory", help="folder containing CHR/ and BG/")
    p_disc.add_argument(
        "--theme-max", type=int, default=5,
        help="maximum theme number to scan (default 5)",
    )
    p_disc.set_defaults(func=_cmd_discover)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
