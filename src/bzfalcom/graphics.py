"""Decode decompressed ``.BZ`` payloads into 4-bit planar tiles and palette.

Layout of a tile-sheet payload (32,816 bytes for 16×16 tiles)::

    bytes 0..32767   : tiles, 4 bitplanes per tile, planar
    bytes 32768..+47 : 16 palette entries, 3 bytes each (B, R, G),
                       4-bit components (0..15, scaled << 4 to 0..255)

Tile geometry (T = tile size in pixels, 8 / 16 / 32)::

    bytes_per_row_plane = T // 8
    plane_size          = T * T // 8
    tile_size           = 4 * plane_size

    pixel(x, y): bit 0x80 >> (x & 7) of byte
                 row * bytes_per_row_plane + x // 8
                 in plane p contributes value 1 << p
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

try:
    from PIL import Image

    _HAS_PILLOW = True
except ImportError:  # pragma: no cover - Pillow is optional
    Image = None  # type: ignore[assignment]
    _HAS_PILLOW = False

from .codec import decompress_file

__all__ = [
    "PIXEL_BYTES",
    "PALETTE_BYTES",
    "PALETTE_ENTRIES",
    "TILE_SIZES",
    "palette_from_bytes",
    "palette_to_rgba",
    "palette_indices",
    "decode_tiles",
    "decode_file",
    "sheet",
    "assemble_sprite",
    "cell_code_to_tile",
    "theme_variants",
    "decode_theme",
]

PIXEL_BYTES = 32768
PALETTE_BYTES = 48
PALETTE_ENTRIES = 16

#: Tile edge lengths the planar layout supports (16×16 is what the game uses).
TILE_SIZES = (8, 16, 32)


def _check_tile(tile: int) -> int:
    """Validate a tile edge length and return the bytes it occupies."""
    if isinstance(tile, bool) or not isinstance(tile, int):
        raise ValueError(f"tile size must be an int, got {tile!r}")
    if tile not in TILE_SIZES:
        raise ValueError(
            f"unsupported tile size {tile!r}: expected one of {TILE_SIZES}"
        )
    block = (tile // 8) * tile * 4
    if PIXEL_BYTES % block:
        raise ValueError(
            f"tile size {tile} does not divide the {PIXEL_BYTES}-byte tile area"
        )
    return block


def _check_palette_index(index: Optional[int], name: str) -> Optional[int]:
    """Validate a palette index (0..15) or ``None``."""
    if index is None:
        return None
    if isinstance(index, bool) or not isinstance(index, int):
        raise ValueError(f"{name} must be an int or None, got {index!r}")
    if not 0 <= index < PALETTE_ENTRIES:
        raise ValueError(
            f"{name} out of range: {index} (expected 0..{PALETTE_ENTRIES - 1})"
        )
    return index


def _palette_triples(data: bytes) -> List[Tuple[int, int, int]]:
    """Parse the 48-byte palette trailer into 16 (B, R, G) 4-bit triples."""
    if len(data) < PIXEL_BYTES + PALETTE_BYTES:
        raise ValueError(
            f"data too short for palette: {len(data)} < "
            f"{PIXEL_BYTES + PALETTE_BYTES}"
        )
    palette = data[PIXEL_BYTES : PIXEL_BYTES + PALETTE_BYTES]
    return [(palette[i * 3], palette[i * 3 + 1], palette[i * 3 + 2])
            for i in range(PALETTE_ENTRIES)]


def palette_from_bytes(data: bytes) -> List[Tuple[int, int, int]]:
    """Parse the 48-byte palette trailer into 16 RGB triples.

    Stored as (B, R, G) triples with 4-bit components (0..15), scaled by 17
    to 0..255 (the original loader shifts left by 4).
    """
    return [(r * 17, g * 17, b * 17) for b, r, g in _palette_triples(data)]


def palette_to_rgba(data: bytes, alpha: int = 255) -> List[Tuple[int, int, int, int]]:
    """Parse the 48-byte palette trailer into 16 RGBA quads.

    Stored as (B, R, G) triples with 4-bit components (0..15), scaled by 17
    to 0..255.  *alpha* is applied to every entry.
    """
    if not 0 <= alpha <= 255:
        raise ValueError(f"alpha out of range: {alpha} (expected 0..255)")
    return [
        (r * 17, g * 17, b * 17, alpha) for b, r, g in _palette_triples(data)
    ]


def _pillow_palette(
    colors: List[Tuple[int, int, int]], transparent_index: Optional[int]
) -> bytes:
    """Return a 256-entry RGB palette, blackening the transparent index.

    The transparent entry is written as black so converting to RGBA yields
    ``(0, 0, 0, 0)`` for those pixels, matching the per-pixel decoder.
    """
    palette = bytearray()
    for index, (r, g, b) in enumerate(colors):
        if index == transparent_index:
            palette += b"\x00\x00\x00"
        else:
            palette += bytes((r, g, b))
    palette += bytes(3 * (256 - len(colors)))
    return bytes(palette)


def _tile_grid(pixels: bytes, base: int, tile: int) -> bytes:
    """Return the palette indices (row-major, ``tile * tile`` bytes) of one tile."""
    bpr = tile // 8          # bytes per row per plane
    plane = bpr * tile       # bytes per plane
    grid = bytearray(tile * tile)
    at = 0
    for y in range(tile):
        row = base + y * bpr
        for x in range(tile):
            byte = row + (x >> 3)
            mask = 0x80 >> (x & 7)
            value = 0
            if pixels[byte] & mask:
                value |= 1
            if pixels[byte + plane] & mask:
                value |= 2
            if pixels[byte + 2 * plane] & mask:
                value |= 4
            if pixels[byte + 3 * plane] & mask:
                value |= 8
            grid[at] = value
            at += 1
    return bytes(grid)


def palette_indices(data: bytes, tile: int = 16) -> List[bytes]:
    """Decode the raw palette-index grids of every tile.

    This is the Pillow-free core of :func:`decode_tiles`: each entry holds
    ``tile * tile`` palette indices in row-major order, so callers can inspect
    or export the pixels without any imaging dependency.

    Parameters
    ----------
    data:
        Decompressed ``.BZ`` payload (pixel bytes + palette trailer).
    tile:
        Tile size in pixels: 8, 16, or 32.

    Returns
    -------
    list of :class:`bytes`
        One index grid per tile (``PIXEL_BYTES // (tile*tile/2)`` of them).
    """
    block = _check_tile(tile)
    if len(data) < PIXEL_BYTES:
        raise ValueError(
            f"data too short for tiles: {len(data)} < {PIXEL_BYTES}"
        )
    pixels = data[:PIXEL_BYTES]
    return [
        _tile_grid(pixels, t * block, tile) for t in range(PIXEL_BYTES // block)
    ]


def decode_tiles(
    data: bytes,
    tile: int = 16,
    transparent_index: Optional[int] = None,
) -> List:
    """Decode all tiles from decompressed ``.BZ`` payload bytes.

    Parameters
    ----------
    data:
        Decompressed ``.BZ`` payload (pixel bytes + palette trailer).
    tile:
        Tile size in pixels: 8, 16, or 32.
    transparent_index:
        Palette index to treat as fully transparent (alpha 0).  For CHR unit
        sheets this is normally 15.

    Returns
    -------
    list of :class:`PIL.Image.Image` (RGBA) if Pillow is installed, otherwise
    a list of raw pixel tuples.

    Raises
    ------
    ValueError
        If *tile* is not 8/16/32, *transparent_index* is outside 0..15, or
        *data* is too short.
    """
    transparent_index = _check_palette_index(transparent_index, "transparent_index")
    grids = palette_indices(data, tile=tile)
    colors = palette_from_bytes(data)

    tiles: List = []
    if not _HAS_PILLOW:
        # No Pillow: return raw RGBA tuples instead.
        for grid in grids:
            frames: List[Tuple[int, ...]] = []
            for value in grid:
                if value == transparent_index:
                    frames.append((0, 0, 0, 0))
                else:
                    frames.append((*colors[value], 255))
            tiles.append(tuple(frames))
        return tiles

    # Build the image through an indexed image: Pillow converts the whole
    # tile in C, which is ~10x faster than assigning 65k pixels one by one.
    palette = _pillow_palette(colors, transparent_index)
    for grid in grids:
        im = Image.frombytes("P", (tile, tile), grid)
        im.putpalette(palette)
        if transparent_index is not None:
            im.info["transparency"] = transparent_index
        tiles.append(im.convert("RGBA"))

    return tiles


def decode_file(
    path: str, tile: int = 16, transparent_index: Optional[int] = None
) -> List:
    """Read, decompress, and decode a ``.BZ`` file in one call."""
    raw = decompress_file(path)
    return decode_tiles(raw, tile=tile, transparent_index=transparent_index)


def sheet(tiles: Sequence, cols: int = 16):
    """Pack tiles into a single sprite-sheet image (requires Pillow).

    Parameters
    ----------
    tiles:
        Sequence of :class:`PIL.Image.Image` (all the same size).
    cols:
        Number of columns in the sheet.

    Returns
    -------
    :class:`PIL.Image.Image`

    Raises
    ------
    ValueError
        If *tiles* is empty, *cols* is not a positive integer, or the tiles do
        not all share one size.
    """
    if not _HAS_PILLOW:
        raise RuntimeError("Pillow is required for sheet()")
    if not tiles:
        raise ValueError("no tiles to sheet")
    if isinstance(cols, bool) or not isinstance(cols, int) or cols < 1:
        raise ValueError(f"cols must be a positive integer, got {cols!r}")

    first = tiles[0]
    tw, th = first.size
    for i, im in enumerate(tiles):
        if im.size != (tw, th):
            raise ValueError(
                f"tile {i} is {im.size[0]}x{im.size[1]}, "
                f"expected {tw}x{th} like tile 0"
            )

    rows = (len(tiles) + cols - 1) // cols
    out = Image.new("RGBA", (cols * tw, rows * th), (0, 0, 0, 0))
    for i, im in enumerate(tiles):
        out.paste(im, ((i % cols) * tw, (i // cols) * th))
    return out


def assemble_sprite(
    tiles: Sequence,
    tl: int,
    tr: int,
    bl: int,
    br: int,
    scale: int = 1,
):
    """Assemble four tiles into one sprite (TL/TR/BL/BR order).

    Falcom unit and leader graphics are stored as four separate 16×16 tiles
    that must be assembled into a 32×32 sprite before display:

        [TL][TR]
        [BL][BR]

    Parameters
    ----------
    tiles:
        Sequence of decoded tile images (as returned by :func:`decode_tiles`).
    tl, tr, bl, br:
        Tile indices for top-left, top-right, bottom-left, bottom-right.
    scale:
        Integer upscale factor applied to the assembled sprite (default 1,
        i.e. 32×32 native).  Use 2 → 64×64, 3 → 96×96, etc.  NEAREST is used
        so pixel art stays crisp; scale fractionally with Pillow directly.

    Returns
    -------
    :class:`PIL.Image.Image` (RGBA), size ``32 * scale × 32 * scale``.

    Raises
    ------
    RuntimeError
        If Pillow is not installed.
    IndexError
        If any tile index is out of range.
    ValueError
        If *scale* is not a positive integer.
    """
    if not _HAS_PILLOW:
        raise RuntimeError("Pillow is required for assemble_sprite()")
    if isinstance(scale, bool) or not isinstance(scale, int) or scale < 1:
        raise ValueError(f"scale must be a positive integer, got {scale!r}")

    indices = (tl, tr, bl, br)
    for name, index in zip(("tl", "tr", "bl", "br"), indices):
        if isinstance(index, bool) or not isinstance(index, int):
            raise IndexError(f"{name} must be an int tile index, got {index!r}")
        if not 0 <= index < len(tiles):
            raise IndexError(
                f"{name} tile index {index} out of range (0..{len(tiles) - 1})"
            )

    tile_imgs = [tiles[i] for i in indices]
    tw, th = tile_imgs[0].size
    sprite = Image.new("RGBA", (tw * 2, th * 2), (0, 0, 0, 0))
    sprite.paste(tile_imgs[0], (0, 0), tile_imgs[0])
    sprite.paste(tile_imgs[1], (tw, 0), tile_imgs[1])
    sprite.paste(tile_imgs[2], (0, th), tile_imgs[2])
    sprite.paste(tile_imgs[3], (tw, th), tile_imgs[3])

    if scale != 1:
        sprite = sprite.resize((tw * 2 * scale, th * 2 * scale), Image.NEAREST)
    return sprite


def cell_code_to_tile(code: int) -> int:
    """Return the BG tile index for a map cell code.

    In the original game, a map cell code ``(family << 4) | variant`` maps
    directly to the corresponding BG tile index.  For example, castle center
    ``0x14`` (Blue) is BG tile ``0x14`` (20), castle frame ``0x70`` is tile
    ``0x70`` (112), etc.

    Parameters
    ----------
    code:
        Map cell code (0..255).

    Returns
    -------
    int
        The BG tile index (same value as the cell code).
    """
    if isinstance(code, bool) or not isinstance(code, int):
        raise ValueError(f"cell code must be an int, got {code!r}")
    if not 0 <= code <= 0xFF:
        raise ValueError(f"cell code out of range: {code}")
    return code


def theme_variants(
    directory: Union[str, Path], theme: int
) -> Dict[str, Dict[str, str]]:
    """Discover available CHR/BG variants for a theme in a directory.

    Scans *directory* for files matching ``C_{theme}{variant}.BZ`` and
    ``B_{theme}{variant}.BZ``.  Theme numbers are multiplied by 10 in the
    filename (e.g. theme 1 → ``010``, theme 4 → ``040``).

    Known variants:
      * CHR: ``S`` (small), ``M`` (medium), ``L1``-``L4`` (large)
      * BG:  ``S``, ``M``, ``L``

    Parameters
    ----------
    directory:
        Path to a folder containing ``CHR/`` and ``BG/`` subfolders (or the
        files directly).
    theme:
        Theme number (1..99).

    Returns
    -------
    dict
        Keys ``"chr"`` and ``"bg"``, each mapping variant name → full path
        (or empty dict if none found).

    Raises
    ------
    ValueError
        If *theme* is not an integer between 1 and 99.
    """
    if isinstance(theme, bool) or not isinstance(theme, int):
        raise ValueError(f"theme must be an int, got {theme!r}")
    if not 1 <= theme <= 99:
        raise ValueError(f"theme out of range: {theme} (expected 1..99)")

    d = Path(directory)
    theme_str = f"{theme * 10:03d}"
    result: Dict[str, Dict[str, str]] = {"chr": {}, "bg": {}}

    chr_variants = ["S", "M", "L1", "L2", "L3", "L4"]
    bg_variants = ["S", "M", "L"]

    for subdir in ("CHR", "BG"):
        sub = d / subdir
        if not sub.is_dir():
            sub = d  # files may be in the directory root
        variants = chr_variants if subdir == "CHR" else bg_variants
        key = "chr" if subdir == "CHR" else "bg"
        for v in variants:
            fname = f"{subdir[0]}_{theme_str}{v}.BZ"
            p = sub / fname
            if p.is_file():
                result[key][v] = str(p)

    return result


def decode_theme(
    directory: Union[str, Path],
    theme: int,
    tile: int = 16,
    transparent_index: Optional[int] = 15,
) -> Dict[str, Dict[str, List]]:
    """Convenience: discover and decode all variants for a theme.

    Returns a dict with keys ``"chr"`` and ``"bg"``, each mapping variant
    name → list of decoded tile images (as from :func:`decode_tiles`).

    Parameters
    ----------
    directory:
        Path containing ``CHR/`` and ``BG/`` subfolders.
    theme:
        Theme number (1..99).
    tile:
        Tile size in pixels (8, 16, or 32).
    transparent_index:
        Palette index treated as transparent (CHR units use 15; BG uses None).

    Returns
    -------
    dict
        ``{"chr": {variant: [tiles]}, "bg": {variant: [tiles]}}``.
    """
    found = theme_variants(directory, theme)
    result: Dict[str, Dict[str, List]] = {"chr": {}, "bg": {}}
    for key in ("chr", "bg"):
        for variant, path in found[key].items():
            ti = transparent_index if key == "chr" else None
            result[key][variant] = decode_tiles(
                decompress_file(path), tile=tile, transparent_index=ti
            )
    return result
