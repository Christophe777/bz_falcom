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
    tiles = decode_tiles(raw, tile=16, transparent_index=15)

Inspect a file without decoding any pixels:

    from bzfalcom import chunks

    for chunk in chunks(open("C_010M.BZ", "rb").read()):
        print(chunk.number, chunk.mode, chunk.size)

The library targets Python 3.8+ and uses only the standard library. Pillow is
optional and only needed for image rendering helpers.

Modules
-------
- :mod:`bzfalcom.codec` — low-level chunked-LZ decompression
- :mod:`bzfalcom.graphics` — 4-bit planar tile + palette decoding
"""

from .codec import (
    BZError,
    ChunkInfo,
    chunks,
    decompress,
    decompress_file,
    decompress_with_chunks,
)
from .graphics import (
    assemble_sprite,
    cell_code_to_tile,
    decode_file,
    decode_theme,
    decode_tiles,
    palette_from_bytes,
    palette_indices,
    palette_to_rgba,
    sheet,
    theme_variants,
)

__all__ = [
    "BZError",
    "ChunkInfo",
    "assemble_sprite",
    "cell_code_to_tile",
    "chunks",
    "decode_file",
    "decode_theme",
    "decode_tiles",
    "decompress",
    "decompress_file",
    "decompress_with_chunks",
    "palette_from_bytes",
    "palette_indices",
    "palette_to_rgba",
    "sheet",
    "theme_variants",
]

__version__ = "0.2.0"
