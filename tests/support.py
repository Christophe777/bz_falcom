"""Helpers that build real ``.BZ`` byte streams for the tests.

The decoders are exercised against synthetic streams rather than hand-written
byte strings so the fixtures stay readable and each test can express exactly
the token it cares about.
"""

from __future__ import annotations

import struct
from typing import Iterable, List, Optional, Tuple

from bzfalcom.graphics import PALETTE_BYTES, PALETTE_ENTRIES, PIXEL_BYTES


def chunk(payload: bytes, more: bool = False) -> bytes:
    """Wrap a chunk payload: ``u16le size`` + payload + more flag."""
    size = len(payload) + 2
    if size > 0xFFFF:
        raise ValueError("chunk payload too large for the 16-bit size field")
    return struct.pack("<H", size) + payload + bytes([1 if more else 0])


def bz_file(*chunks: bytes) -> bytes:
    """Concatenate already-wrapped chunks into a complete ``.BZ`` file."""
    return b"".join(chunks)


def literal_run(data: bytes) -> bytes:
    """Encode *data* as byte-LZ long literal runs (``001 nnnnn b``)."""
    if not data:
        return b""
    out = bytearray()
    i = 0
    while i < len(data):
        n = min(len(data) - i, 0x1FFF)
        out += bytes([0x20 | (n >> 8), n & 0xFF]) + data[i : i + n]
        i += n
    # A long literal-run control byte is always >= 0x20, so the first byte also
    # selects byte-LZ mode when the payload is handed straight to decompress().
    return bytes(out)


def short_literal_run(data: bytes) -> bytes:
    """Encode *data* as byte-LZ short literal runs (``000 nnnnn``)."""
    if not data:
        return b""
    if len(data) > 0x1F:
        raise ValueError("short literal run holds at most 31 bytes")
    return bytes([len(data)]) + data


def back_ref(offset: int, length: int = 4) -> bytes:
    """Encode a byte-LZ back-reference ``1xx ooooo b`` (offset <= 0x1FFF)."""
    if not 4 <= length <= 7:
        raise ValueError("a plain back-reference covers 4..7 bytes")
    if not 1 <= offset <= 0x1FFF:
        raise ValueError("back-reference offset must be 1..0x1FFF")
    control = 0x80 | ((length - 4) << 5) | (offset >> 8)
    return bytes([control, offset & 0xFF])


def short_rle(value: int, count: int) -> bytes:
    """Encode a byte-LZ short RLE run ``01 0 nnnn v`` (4..19 copies)."""
    if not 4 <= count <= 19:
        raise ValueError("short RLE covers 4..19 bytes")
    return bytes([0x40 | (count - 4), value])


def long_rle(value: int, count: int) -> bytes:
    """Encode a byte-LZ long RLE run ``01 1 nnnn b v`` (4..4099 copies)."""
    if not 4 <= count <= 0xFFF + 4:
        raise ValueError("long RLE covers 4..4099 bytes")
    n = count - 4
    return bytes([0x50 | (n >> 8), n & 0xFF, value])


def mode0_literals(values: Iterable[int]) -> bytes:
    """Encode a mode-0 (bit-flag) payload emitting *values* as literals.

    Bit-flag streams interleave a flag group with the data bytes it announces:
    the first group is a single byte (8 flags), later groups are 16-bit words
    read from the current data position, so a group's word is written before
    the data of the tokens it covers.  The number of literals must therefore
    fill whole groups and leave room for the 7-bit end marker in the last one,
    which the values used in the tests do.
    """
    tokens: List[Tuple[List[int], bytes]] = [([0], bytes([v])) for v in values]
    tokens.append(([1, 1, 0, 0, 0, 0, 0], b"\x00"))  # 13-bit offset 0 = end

    out = bytearray([0])  # mode byte
    bits_in_word: List[int] = []
    word_data = bytearray()
    width = 8

    def flush() -> None:
        nonlocal bits_in_word, word_data, width
        flags = sum(bit << i for i, bit in enumerate(bits_in_word))
        if width == 8:
            out.append(flags)
        else:
            out.extend(struct.pack("<H", flags))
        out.extend(word_data)
        bits_in_word = []
        word_data = bytearray()
        width = 16

    for bits, data in tokens:
        if len(bits_in_word) + len(bits) > width:
            raise ValueError(
                "mode0_literals: token does not align with a flag word; use a "
                "value count that fills whole groups"
            )
        bits_in_word.extend(bits)
        word_data.extend(data)
        if len(bits_in_word) == width:
            flush()

    if bits_in_word:
        while len(bits_in_word) < width:
            bits_in_word.append(0)
        flush()

    return bytes(out)


def make_payload(tile: int = 16, transparent: Optional[int] = None) -> bytes:
    """Build a tile payload whose tile *t* is filled with palette index ``t % 16``."""
    bpr = tile // 8
    plane = bpr * tile
    block = plane * 4
    count = PIXEL_BYTES // block
    pixels = bytearray(PIXEL_BYTES)
    for t in range(count):
        base = t * block
        index = t % PALETTE_ENTRIES
        for p in range(4):
            if index >> p & 1:
                start = base + p * plane
                pixels[start : start + plane] = b"\xff" * plane

    palette = bytearray(PALETTE_BYTES)
    for i in range(PALETTE_ENTRIES):
        palette[i * 3] = i          # B
        palette[i * 3 + 1] = 15 - i  # R
        palette[i * 3 + 2] = i      # G
    return bytes(pixels) + bytes(palette)


def payload_file(tile: int = 16) -> bytes:
    """Build a complete single-chunk ``.BZ`` file holding :func:`make_payload`."""
    return chunk(literal_run(make_payload(tile)))
