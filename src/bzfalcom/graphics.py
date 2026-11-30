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
from typing import List, Sequence, Tuple

try:
    from PIL import Image

    _HAS_PILLOW = True
except ImportError:  # pragma: no cover - Pillow is optional
    Image = None  # type: ignore[assignment]
    _HAS_PILLOW = False

from .codec import decompress

__all__ = [
    "PIXEL_BYTES",
    "PALETTE_BYTES",
    "PALETTE_ENTRIES",
    "palette_from_bytes",
    "palette_to_rgba",
    "decode_tiles",
    "decode_file",
    "sheet",
    "assemble_sprite",
    "cell_code_to_tile",
    "theme_variants",
]

PIXEL_BYTES = 32768
PALETTE_BYTES = 48
PALETTE_ENTRIES = 16


def palette_from_bytes(data: bytes) -> List[Tuple[int, int, int]]:
    """Parse the 48-byte palette trailer into 16 RGB triples.

    Stored as (B, R, G) triples with 4-bit components (0..15), scaled by 17
    to 0..255 (the original loader shifts left by 4).
    """
    if len(data) < PIXEL_BYTES + PALETTE_BYTES:
        raise ValueError(
            f"data too short for palette: {len(data)} < "
            f"{PIXEL_BYTES + PALETTE_BYTES}"
        )
    palette = data[PIXEL_BYTES : PIXEL_BYTES + PALETTE_BYTES]
    colors: List[Tuple[int, int, int]] = []
    for i in range(PALETTE_ENTRIES):
        b, r, g = palette[i * 3], palette[i * 3 + 1], palette[i * 3 + 2]
        colors.append((r * 17, g * 17, b * 17))
    return colors


def decode_tiles(
    data: bytes,
    tile: int = 16,
    transparent_index: int | None = None,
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
    """
    if len(data) < PIXEL_BYTES:
        raise ValueError(
            f"data too short for tiles: {len(data)} < {PIXEL_BYTES}"
        )

    pixels = data[:PIXEL_BYTES]
    colors = palette_from_bytes(data)

    bpr = tile // 8          # bytes per row per plane
    plane = bpr * tile       # bytes per plane
    block = plane * 4        # bytes per tile (4 planes)
    count = PIXEL_BYTES // block

    tiles: List = []
    for t in range(count):
        base = t * block
        if _HAS_PILLOW:
            im = Image.new("RGBA", (tile, tile))
            px = im.load()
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
                    if value == transparent_index:
                        px[x, y] = (0, 0, 0, 0)
                    else:
                        r, g, b = colors[value]
                        px[x, y] = (r, g, b, 255)
            tiles.append(im)
        else:
            # No Pillow: return raw RGBA tuples instead.
            frames: List[Tuple[int, ...]] = []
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
                    if value == transparent_index:
                        frames.append((0, 0, 0, 0))
                    else:
                        frames.append((*colors[value], 255))
            tiles.append(tuple(frames))  # type: ignore[assignment]

    return tiles


def decode_file(
    path: str, tile: int = 16, transparent_index: int | None = None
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
    """
    if not _HAS_PILLOW:
        raise RuntimeError("Pillow is required for sheet()")
    if not tiles:
        raise ValueError("no tiles to sheet")

    first = tiles[0]
    tw, th = first.size
    rows = (len(tiles) + cols - 1) // cols
    out = Image.new("RGBA", (cols * tw, rows * th), (0, 0, 0, 0))
    for i, im in enumerate(tiles):
        out.paste(im, ((i % cols) * tw, (i // cols) * th))
    return out


def palette_to_rgba(data: bytes, alpha: int = 255) -> List[Tuple[int, int, int, int]]:
    """Parse the 48-byte palette trailer into 16 RGBA quads.

    Stored as (B, R, G) triples with 4-bit components (0..15), scaled by 17
    to 0..255.  *alpha* is applied to every entry.
    """
    if len(data) < PIXEL_BYTES + PALETTE_BYTES:
        raise ValueError(
            f"data too short for palette: {len(data)} < "
            f"{PIXEL_BYTES + PALETTE_BYTES}"
        )
    palette = data[PIXEL_BYTES : PIXEL_BYTES + PALETTE_BYTES]
    colors: List[Tuple[int, int, int, int]] = []
    for i in range(PALETTE_ENTRIES):
        b, r, g = palette[i * 3], palette[i * 3 + 1], palette[i * 3 + 2]
        colors.append((r * 17, g * 17, b * 17, alpha))
    return colors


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
        i.e. 32×32 native).  Use 1.5 → 48×48, 2 → 64×64, etc.  Only whole
        numbers are supported; use Pillow directly for fractional scaling.

    Returns
    -------
    :class:`PIL.Image.Image` (RGBA), size ``32 * scale × 32 * scale``.

    Raises
    ------
    RuntimeError
        If Pillow is not installed.
    IndexError
        If any tile index is out of range.
    """
    if not _HAS_PILLOW:
        raise RuntimeError("Pillow is required for assemble_sprite()")

    tile_imgs = [tiles[i] for i in (tl, tr, bl, br)]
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
    if not 0 <= code <= 0xFF:
        raise ValueError(f"cell code out of range: {code}")
    return code


def theme_variants(directory: str | Path, theme: int) -> dict:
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
        Theme number (1..5).

    Returns
    -------
    dict
        Keys ``"chr"`` and ``"bg"``, each mapping variant name → full path
        (or empty dict if none found).
    """
    d = Path(directory)
    theme_str = f"{theme * 10:03d}"
    result: dict = {"chr": {}, "bg": {}}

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
    directory: str | Path,
    theme: int,
    tile: int = 16,
    transparent_index: int | None = 15,
) -> dict:
    """Convenience: discover and decode all variants for a theme.

    Returns a dict with keys ``"chr"`` and ``"bg"``, each mapping variant
    name → list of decoded tile images (as from :func:`decode_tiles`).

    Parameters
    ----------
    directory:
        Path containing ``CHR/`` and ``BG/`` subfolders.
    theme:
        Theme number (1..5).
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
    result: dict = {"chr": {}, "bg": {}}
    for key, kind in (("chr", "chr"), ("bg", "bg")):
        for variant, path in found[key].items():
            ti = transparent_index if kind == "chr" else None
            result[key][variant] = decode_tiles(
                decompress_file(path), tile=tile, transparent_index=ti
            )
    return result

