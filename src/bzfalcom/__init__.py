"""bzfalcom — Decoder for Falcom's proprietary .BZ chunked-LZ graphics format.

Used in Lord Monarch Online (DS7E_WIN.EXE, 1997) and related Nihon Falcom
titles.

This package reverse-engineers the .BZ container and its two internal LZ
modes, decodes the embedded 4-bit planar tiles and 16-colour palette, and
optionally renders tiles to Pillow images.

Quick start
-----------

    from bzfalcom import decompress_file, decode_tiles

    raw = decompress_file("C_010M.BZ")
    tiles = decode_tiles(raw, tile_size=16, transparent_index=15)

The library targets Python 3.8+ and uses only the standard library. Pillow is
optional and only needed for image rendering helpers.

Modules
-------
- :mod:`bzfalcom.codec` — low-level chunked-LZ decompression
- :mod:`bzfalcom.graphics` — 4-bit planar tile + palette decoding
"""

from .codec import BZError, decompress, decompress_file
from .graphics import (
    assemble_sprite,
    cell_code_to_tile,
    decode_tiles,
    decode_file,
    palette_from_bytes,
    palette_to_rgba,
    sheet,
    theme_variants,
    decode_theme,
)

__all__ = [
    "BZError",
    "decompress",
    "decompress_file",
    "decode_tiles",
    "decode_file",
    "palette_from_bytes",
    "palette_to_rgba",
    "sheet",
    "assemble_sprite",
    "cell_code_to_tile",
    "theme_variants",
    "decode_theme",
]

__version__ = "0.2.0"
