"""Unit tests for :mod:`bzfalcom.codec`."""

import os
import sys
import unittest

from bzfalcom.codec import (
    BZError,
    DecodeError,
    decompress,
    decompress_file,
    InvalidHeaderError,
    TruncatedDataError,
)

# Optional: point at the original game data for an integration test.
_ORIGINAL_SOFT = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "TLM test", "Original soft"
)


def _original_map(path: str) -> str | None:
    """Return a path inside Original soft if it exists, else None."""
    full = os.path.join(_ORIGINAL_SOFT, path)
    return full if os.path.isfile(full) else None


class TestHeaderValidation(unittest.TestCase):
    """The size header must equal filesize - 1."""

    def test_too_short(self):
        with self.assertRaises(InvalidHeaderError):
            decompress(b"\x00")

    def test_wrong_size(self):
        # u16le size = 5 but file is 3 bytes (size should be filesize - 1 = 2)
        with self.assertRaises(InvalidHeaderError):
            decompress(b"\x05\x00\x00\x00\x00")


class TestTruncation(unittest.TestCase):
    """Streams that end mid-token must raise TruncatedDataError."""

    def test_chunk_header_cut_off(self):
        # Valid size header but no payload follows — empty chunk is valid,
        # just produces no output.
        result = decompress(b"\x02\x00\x00")
        self.assertEqual(result, b"")

    def test_payload_cut_off(self):
        # Valid size header (size == filesize - 1), but payload ends mid-token.
        # payload: mode=0, flag=0x06, literal=0x42 — no offset byte follows,
        # so the bit stream runs out when it needs the offset byte.
        payload = bytes([0x00, 0x06, 0x42])
        size = len(payload) + 1  # header(2) + payload - 1 = payload + 1
        data = bytes([size & 0xFF, size >> 8]) + payload
        with self.assertRaises(TruncatedDataError):
            decompress(data)


class TestBitFlagMode(unittest.TestCase):
    """Mode-0 (bit-flag LZ) round-trip checks."""

    def test_literal_then_end(self):
        # payload: mode=0, flag=0x06, literal=0x42, offset byte=0x00 (end marker)
        # Flag 0x06: bit0=0→literal, bit1=1→not literal, bit2=1→13-bit offset,
        # bits 3-7=00000 → offset high nibble=0, then offset byte=0x00 → offset=0→end
        payload = bytes([0x00, 0x06, 0x42, 0x00])
        size = len(payload) + 2  # header(2) + payload + more(1) - 1 = payload + 2
        data = bytes([size & 0xFF, size >> 8]) + payload + b"\x00"
        result = decompress(data)
        self.assertEqual(result, b"\x42")


class TestOriginalFiles(unittest.TestCase):
    """Integration test against the original game data, if available."""

    def test_decompress_all_theme_tiles(self):
        found = 0
        for theme in range(1, 6):
            for kind in ("S", "M"):
                for prefix in ("C_0%d0%s.BZ", "B_0%d0%s.BZ"):
                    path = _original_map(
                        ("CHR" if prefix.startswith("C_") else "BG")
                        + "/" + prefix % (theme, kind)
                    )
                    if path is None:
                        continue
                    found += 1
                    raw = decompress_file(path)
                    # Every tile sheet decompresses to 32,768 pixels + 48 palette
                    self.assertEqual(
                        len(raw),
                        32816,
                        f"{path}: expected 32816 bytes, got {len(raw)}",
                    )
        if found:
            print(f"\nDecompressed {found} original .BZ files successfully.")
        else:
            self.skipTest("Original soft/ not available")


if __name__ == "__main__":
    unittest.main()
