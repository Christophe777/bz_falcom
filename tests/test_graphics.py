"""Unit tests for :mod:`bzfalcom.graphics`."""

import os
import unittest

from bzfalcom.codec import decompress_file
from bzfalcom.graphics import (
    PALETTE_BYTES,
    PALETTE_ENTRIES,
    PIXEL_BYTES,
    decode_tiles,
    decode_file,
    palette_from_bytes,
)

_ORIGINAL_SOFT = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "TLM test", "Original soft"
)


def _original_map(path: str) -> str | None:
    full = os.path.join(_ORIGINAL_SOFT, path)
    return full if os.path.isfile(full) else None


class TestPalette(unittest.TestCase):
    """Palette parsing from the 48-byte trailer."""

    def test_all_black(self):
        palette = bytes([0] * PALETTE_BYTES)
        colors = palette_from_bytes(b"\x00" * PIXEL_BYTES + palette)
        self.assertEqual(len(colors), PALETTE_ENTRIES)
        self.assertTrue(all(c == (0, 0, 0) for c in colors))

    def test_known_values(self):
        # First entry: B=0x00, R=0x07, G=0x00 → scaled (0x07*17, 0, 0) = (119, 0, 0)
        palette = bytearray(PALETTE_BYTES)
        palette[0] = 0x00  # B
        palette[1] = 0x07  # R
        palette[2] = 0x00  # G
        colors = palette_from_bytes(b"\x00" * PIXEL_BYTES + bytes(palette))
        self.assertEqual(colors[0], (119, 0, 0))


class TestTileDecode(unittest.TestCase):
    """Tile decoding produces the right count and dimensions."""

    def test_synthetic_all_zero(self):
        # All-zero tiles → palette index 0 everywhere.
        data = b"\x00" * (PIXEL_BYTES + PALETTE_BYTES)
        tiles = decode_tiles(data, tile=16, transparent_index=15)
        self.assertEqual(len(tiles), 256)

    def test_original_theme1_bg_m(self):
        path = _original_map("BG/B_010M.BZ")
        if path is None:
            self.skipTest("Original soft/ not available")
        tiles = decode_file(path, tile=16, transparent_index=15)
        self.assertEqual(len(tiles), 256)


if __name__ == "__main__":
    unittest.main()
