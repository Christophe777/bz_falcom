"""Command-line entry point: ``python -m bzfalcom [COMMAND] FILE …``.

Commands:

* ``sheet`` (default): decode a .BZ file and save a sprite-sheet PNG.
* ``sprite``: decode a .BZ file, assemble 4 tiles into one sprite, save PNG.
* ``tile``: save one decoded tile as a PNG.
* ``info``: print the chunk table, output size and palette of a .BZ file.
* ``discover``: scan a directory for theme variants and print a summary.

For convenience a leading ``.BZ`` path with no command word is treated as
``sheet``, so the historical ``python -m bzfalcom FILE.BZ`` form keeps working.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .codec import decompress_file, decompress_with_chunks
from .graphics import (
    PALETTE_BYTES,
    PALETTE_ENTRIES,
    PIXEL_BYTES,
    TILE_SIZES,
    assemble_sprite,
    decode_tiles,
    palette_from_bytes,
    sheet,
    theme_variants,
)

COMMANDS = ("sheet", "sprite", "tile", "info", "discover")


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected an integer, got {text!r}")
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {value}")
    return value


def _palette_index(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected an integer, got {text!r}")
    if not 0 <= value < PALETTE_ENTRIES:
        raise argparse.ArgumentTypeError(
            f"must be 0..{PALETTE_ENTRIES - 1}, got {value}"
        )
    return value


def _load(args: argparse.Namespace):
    """Decompress from ``--file``, printing a clean message on failure."""
    try:
        return decompress_file(args.file)
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc.filename}", file=sys.stderr)
    except OSError as exc:
        print(f"error: cannot read {args.file}: {exc.strerror or exc}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {args.file}: {exc}", file=sys.stderr)
    return None


def _save(image, path: str) -> bool:
    if not hasattr(image, "save"):
        print(
            "error: image output needs Pillow; install with "
            "'pip install bzfalcom[pillow]'",
            file=sys.stderr,
        )
        return False
    try:
        image.save(path)
    except (OSError, ValueError) as exc:
        reason = getattr(exc, "strerror", None) or exc
        print(f"error: cannot write {path}: {reason}", file=sys.stderr)
        return False
    return True


def _decode(args: argparse.Namespace):
    raw = _load(args)
    if raw is None:
        return None
    try:
        return decode_tiles(
            raw, tile=args.tile, transparent_index=args.transparent
        )
    except ValueError as exc:
        print(f"error: {args.file}: {exc}", file=sys.stderr)
        return None


def _cmd_sheet(args: argparse.Namespace) -> int:
    tiles = _decode(args)
    if tiles is None:
        return 1
    try:
        image = sheet(tiles, cols=args.cols)
    except (ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not _save(image, args.output):
        return 1
    print(f"wrote {args.output} ({len(tiles)} tiles, {args.cols} cols)")
    return 0


def _cmd_sprite(args: argparse.Namespace) -> int:
    tiles = _decode(args)
    if tiles is None:
        return 1
    try:
        sprite = assemble_sprite(
            tiles, args.tl, args.tr, args.bl, args.br, scale=args.scale
        )
    except IndexError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not _save(sprite, args.output):
        return 1
    print(
        f"wrote {args.output} (sprite {args.tl}/{args.tr}/{args.bl}/{args.br}, "
        f"{sprite.size[0]}x{sprite.size[1]})"
    )
    return 0


def _cmd_tile(args: argparse.Namespace) -> int:
    tiles = _decode(args)
    if tiles is None:
        return 1
    if not 0 <= args.index < len(tiles):
        print(
            f"error: tile index {args.index} out of range "
            f"(0..{len(tiles) - 1})",
            file=sys.stderr,
        )
        return 2
    image = tiles[args.index]
    if args.scale != 1 and not hasattr(image, "resize"):
        print(
            "error: --scale needs Pillow; install with "
            "'pip install bzfalcom[pillow]'",
            file=sys.stderr,
        )
        return 1
    if args.scale != 1:
        from PIL import Image

        w, h = image.size
        image = image.resize((w * args.scale, h * args.scale), Image.NEAREST)
    if not _save(image, args.output):
        return 1
    print(
        f"wrote {args.output} (tile {args.index}, "
        f"{image.size[0]}x{image.size[1]})"
    )
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    try:
        data = Path(args.file).read_bytes()
    except FileNotFoundError:
        print(f"error: file not found: {args.file}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: cannot read {args.file}: {exc.strerror or exc}", file=sys.stderr)
        return 1

    try:
        raw, table = decompress_with_chunks(data)
    except Exception as exc:  # noqa: BLE001 - report any decode failure cleanly
        print(f"error: {args.file}: {exc}", file=sys.stderr)
        return 1

    # A .BZ file need not hold a tile sheet, so report what is decodable.
    block = (args.tile // 8) * args.tile * 4
    is_tile_sheet = len(raw) >= PIXEL_BYTES + PALETTE_BYTES
    palette = palette_from_bytes(raw) if is_tile_sheet else []

    report = {
        "file": str(args.file),
        "disk_bytes": len(data),
        "chunks": [
            {
                "number": c.number,
                "offset": c.offset,
                "size": c.size,
                "mode": {0: "bit-flag", 1: "byte-lz", -1: "empty"}.get(
                    c.mode, str(c.mode)
                ),
                "more": c.more,
                "decompressed_size": c.decompressed_size,
            }
            for c in table
        ],
        "decompressed_bytes": len(raw),
        "tiles": len(raw) // block,
        "tile_size": args.tile,
        "palette": ["#{:02X}{:02X}{:02X}".format(*rgb) for rgb in palette],
    }

    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    modes = ", ".join(
        f"{c.number}:{report['chunks'][c.number]['mode']}"
        f"={c.decompressed_size}B"
        for c in table
    )
    print(f"file:         {args.file}")
    print(f"on disk:      {len(data)} bytes")
    print(f"chunks:       {len(table)} ({modes})")
    print(f"decompressed: {len(raw)} bytes")
    print(f"tiles:        {report['tiles']} x {args.tile}x{args.tile}")
    if report["palette"]:
        print("palette:      " + " ".join(report["palette"]))
    else:
        print("palette:      (not a tile-sheet payload)")
    return 0


def _cmd_discover(args: argparse.Namespace) -> int:
    d = Path(args.directory)
    if not d.is_dir():
        print(f"error: not a directory: {args.directory}", file=sys.stderr)
        return 2

    found_any = False
    for theme in range(1, args.theme_max + 1):
        found = theme_variants(d, theme)
        if not found["chr"] and not found["bg"]:
            continue
        found_any = True
        print(f"Theme {theme}:")
        for kind in ("chr", "bg"):
            if found[kind]:
                variants = ", ".join(
                    f"{v}={Path(p).name}" for v, p in sorted(found[kind].items())
                )
                print(f"  {kind.upper()}: {variants}")

    if not found_any:
        print(
            f"no C_*/B_*.BZ theme files found under {args.directory}",
            file=sys.stderr,
        )
        return 1
    return 0


def _add_common(parser: argparse.ArgumentParser, default_output: str) -> None:
    parser.add_argument("file", help="path to a .BZ file")
    parser.add_argument(
        "-o",
        "--output",
        default=default_output,
        help=f"output PNG path (default {default_output})",
    )
    parser.add_argument(
        "-t",
        "--tile",
        type=int,
        choices=TILE_SIZES,
        default=16,
        help="tile size in pixels (default 16)",
    )
    parser.add_argument(
        "--transparent",
        type=_palette_index,
        default=15,
        help="palette index treated as transparent (default 15)",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for ``bzfalcom``."""
    parser = argparse.ArgumentParser(
        prog="bzfalcom",
        description="Decode Falcom .BZ graphics files.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # --- sheet ---
    p_sheet = sub.add_parser("sheet", help="decode .BZ → sprite-sheet PNG")
    _add_common(p_sheet, "out.png")
    p_sheet.add_argument(
        "--cols",
        type=_positive_int,
        default=16,
        help="columns in the sprite sheet (default 16)",
    )
    p_sheet.set_defaults(func=_cmd_sheet)

    # --- sprite ---
    p_sprite = sub.add_parser("sprite", help="assemble 4 tiles → sprite PNG")
    _add_common(p_sprite, "sprite.png")
    p_sprite.add_argument("--tl", type=int, required=True, help="top-left tile index")
    p_sprite.add_argument("--tr", type=int, required=True, help="top-right tile index")
    p_sprite.add_argument(
        "--bl", type=int, required=True, help="bottom-left tile index"
    )
    p_sprite.add_argument(
        "--br", type=int, required=True, help="bottom-right tile index"
    )
    p_sprite.add_argument(
        "--scale",
        type=_positive_int,
        default=1,
        help="integer upscale factor (default 1)",
    )
    p_sprite.set_defaults(func=_cmd_sprite)

    # --- tile ---
    p_tile = sub.add_parser("tile", help="save one decoded tile as a PNG")
    _add_common(p_tile, "tile.png")
    p_tile.add_argument(
        "-i", "--index", type=int, required=True, help="tile index to export"
    )
    p_tile.add_argument(
        "--scale",
        type=_positive_int,
        default=1,
        help="integer upscale factor (default 1)",
    )
    p_tile.set_defaults(func=_cmd_tile)

    # --- info ---
    p_info = sub.add_parser(
        "info", help="print chunk table, output size and palette"
    )
    p_info.add_argument("file", help="path to a .BZ file")
    p_info.add_argument(
        "-t",
        "--tile",
        type=int,
        choices=TILE_SIZES,
        default=16,
        help="tile size used for the tile count (default 16)",
    )
    p_info.add_argument(
        "--json", action="store_true", help="print the report as JSON"
    )
    p_info.set_defaults(func=_cmd_info)

    # --- discover ---
    p_disc = sub.add_parser("discover", help="scan directory for theme variants")
    p_disc.add_argument("directory", help="folder containing CHR/ and BG/")
    p_disc.add_argument(
        "--theme-max",
        type=_positive_int,
        default=5,
        help="maximum theme number to scan (default 5)",
    )
    p_disc.set_defaults(func=_cmd_discover)

    return parser


def _with_default_command(argv: list[str]) -> list[str]:
    """Insert ``sheet`` when the first argument is a file rather than a command."""
    if not argv:
        return argv
    first = argv[0]
    if first in COMMANDS or first.startswith("-"):
        return argv
    return ["sheet"] + argv


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    parser = build_parser()
    args = parser.parse_args(_with_default_command(list(argv)))
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
