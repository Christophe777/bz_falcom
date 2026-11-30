"""Chunked-LZ decompression for Falcom ``.BZ`` graphics files.

Reverse-engineered from ``DS7E_WIN.EXE`` (Lord Monarch Online, 1997).  The
format is *not* bzip2 despite the ``.BZ`` extension; it is a proprietary
chunked stream with two internal LZ modes:

* **Mode 0** (payload[0] == 0): bit-flag LZ.  Flags are consumed LSB-first,
  multi-bit fields are assembled MSB-first.  The first flag group is a single
  byte; subsequent groups are 16-bit little-endian refills.
* **Mode 1** (payload[0] != 0): byte LZ with a control byte per token.

A ``.BZ`` file is a sequence of chunks::

    file   = u16le size       # includes the 2 size bytes + payload + more-flag
           payload[size-2]
           u8 more            ; 0 = last chunk, !=0 = more chunks follow

The decompressed payload for tile sheets is 32,768 bytes of 4-bit planar tile
data followed by 48 bytes of palette (16 entries × B,G,R, 4-bit components).
"""

from __future__ import annotations

from .exceptions import (
    BZError,
    DecodeError,
    InvalidHeaderError,
    TruncatedDataError,
)

__all__ = ["BZError", "decompress", "decompress_file"]


class _BitReader:
    """LSB-first bit reader with MSB-first multi-bit field assembly.

    The first flag group is a single byte; later groups are 16-bit LE refills.
    """

    def __init__(self, data: bytes, pos: int) -> None:
        self._data = data
        self._pos = pos + 2          # skip mode byte + flag byte
        self._flags = data[pos + 1]  # first flag byte (8 bits)
        self._left = 8               # bits remaining in current flag group

    def _refill(self) -> None:
        if self._pos + 2 > len(self._data):
            raise TruncatedDataError("ran out of data refilling bit flags")
        self._flags = (
            self._data[self._pos] | (self._data[self._pos + 1] << 8)
        )
        self._pos += 2
        self._left = 16

    def bit(self) -> int:
        """Return the next flag bit (LSB first)."""
        if self._left == 0:
            self._refill()
        bit = self._flags & 1
        self._flags >>= 1
        self._left -= 1
        return bit

    def bits(self, count: int) -> int:
        """Read *count* bits, assembled MSB first."""
        value = 0
        for _ in range(count):
            value = (value << 1) | self.bit()
        return value

    def byte(self) -> int:
        """Read the next raw byte."""
        if self._pos >= len(self._data):
            raise TruncatedDataError("ran out of data reading a literal byte")
        b = self._data[self._pos]
        self._pos += 1
        return b

    def length(self) -> int:
        """Decode a match length from the bit tree.

        Tree::

            1        -> 2
            0 1      -> 3
            0 0 1    -> 4
            0 0 0 1  -> 5
            0 0 0 0 1 -> 6 + 3 bits
            0 0 0 0 0 -> 14 + byte
        """
        if self.bit():
            return 2
        if self.bit():
            return 3
        if self.bit():
            return 4
        if self.bit():
            return 5
        if self.bit():
            return 6 + self.bits(3)
        return 14 + self.byte()


def _copy(out: bytearray, offset: int, count: int) -> None:
    """Copy *count* bytes from ``out[-offset]`` forward, handling overlap."""
    if offset <= 0 or offset > len(out):
        raise DecodeError(
            f"invalid back-reference offset {offset} (output size {len(out)})"
        )
    src = len(out) - offset
    for i in range(count):
        out.append(out[src + i])


def _chunk_bit_flag(data: bytes, pos: int, out: bytearray) -> int:
    """Decode a mode-0 (bit-flag LZ) chunk payload starting at *pos*.

    Returns the position just past the payload.
    """
    r = _BitReader(data, pos)
    while True:
        if not r.bit():
            # Literal byte.
            out.append(r.byte())
            continue

        if not r.bit():
            # 8-bit offset.
            offset = r.byte()
        else:
            # 13-bit offset: 5 bits + byte.
            offset = (r.bits(5) << 8) | r.byte()
            if offset == 0:
                # End-of-chunk marker.
                return r._pos
            if offset == 1:
                # RLE run.
                if r.bit():
                    count = (r.bits(4) << 8) | r.byte()
                else:
                    count = r.bits(4)
                count += 14
                value = r.byte()
                out.extend(bytes([value]) * count)
                continue

        # Back-reference with length from bit tree.
        count = r.length()
        _copy(out, offset, count)
def _chunk_byte_lz(data: bytes, pos: int, end: int, out: bytearray) -> int:
    """Decode a mode-1 (byte LZ) chunk payload from *pos* to *end*."""
    i = pos
    while i < end:
        c = data[i]
        i += 1

        if c & 0x80:
            # 1xx ooooo b: back-ref, offset = (o<<8)|b, len = ((c>>5)&3)+4,
            # then any 011nnnnn tokens chain more bytes from the same source.
            offset = ((c & 0x1F) << 8) | data[i]
            i += 1
            src = len(out) - offset
            if offset <= 0 or src < 0:
                raise DecodeError(
                    f"invalid back-reference offset {offset} "
                    f"(output size {len(out)})"
                )
            count = ((c >> 5) & 3) + 4
            for _ in range(count):
                out.append(out[src])
                src += 1
            # Chain: consecutive 011nnnnn tokens add more bytes from same source.
            while i < end and (data[i] & 0xE0) == 0x60:
                count = data[i] & 0x1F
                i += 1
                for _ in range(count):
                    out.append(out[src])
                    src += 1

        elif c & 0x40:
            # 01 ...: RLE run.
            if c & 0x10:
                # 01 1 nnnn b v: long RLE, count = ((n<<8)|b) + 4.
                count = (((c & 0x0F) << 8) | data[i]) + 4
                value = data[i + 1]
                i += 2
            else:
                # 01 0 nnnn v: short RLE, count = n + 4.
                count = (c & 0x0F) + 4
                value = data[i]
                i += 1
            out.extend(bytes([value]) * count)

        elif c & 0x20:
            # 001 nnnnn b: long literal run, count = (n<<8)|b.
            count = ((c & 0x1F) << 8) | data[i]
            i += 1
            if i + count > end:
                raise TruncatedDataError("literal run overruns chunk")
            out.extend(data[i : i + count])
            i += count

        else:
            # 000 nnnnn: short literal run, count = n.
            count = c & 0x1F
            if i + count > end:
                raise TruncatedDataError("literal run overruns chunk")
            out.extend(data[i : i + count])
            i += count

    return i


def decompress(data: bytes) -> bytes:
    """Decompress a complete ``.BZ`` file (bytes) to raw output bytes.

    Parameters
    ----------
    data:
        Full contents of a ``.BZ`` file.

    Returns
    -------
    bytes
        The decompressed payload (all chunks concatenated).

    Raises
    ------
    InvalidHeaderError
        If the size field does not match the file size.
    TruncatedDataError
        If the stream ends mid-token.
    DecodeError
        If a token is malformed (bad offset, bad length).
    """
    if len(data) < 2:
        raise InvalidHeaderError("file too small for size header")

    size = data[0] | (data[1] << 8)
    if size != len(data) - 1:
        raise InvalidHeaderError(
            f"size field {size} != filesize-1 {len(data) - 1}"
        )

    out = bytearray()
    pos = 0  # start at first chunk's size field

    while True:
        if pos + 2 > len(data):
            raise TruncatedDataError("truncated chunk header")

        chunk_size = data[pos] | (data[pos + 1] << 8)
        end = pos + chunk_size
        if end >= len(data):
            raise TruncatedDataError("chunk overruns end of file")

        body = pos + 2  # payload starts after the chunk's own size field
        more = data[end]

        # Empty payload (chunk_size == 2): nothing to decode, just check more flag.
        if body >= end:
            if more == 0:
                return bytes(out)
            pos = end + 1
            continue

        if data[body] == 0:
            _chunk_bit_flag(data, body, out)
        else:
            _chunk_byte_lz(data, body, end, out)

        if more == 0:
            return bytes(out)

        pos = end + 1


def decompress_file(path: str) -> bytes:
    """Read and decompress a ``.BZ`` file from disk."""
    with open(path, "rb") as fh:
        return decompress(fh.read())

