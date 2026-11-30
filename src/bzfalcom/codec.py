"""Chunked-LZ decompression for Falcom ``.BZ`` graphics files.

Reverse-engineered from ``DS7E_WIN.EXE`` (Lord Monarch Online, 1997).  The
format is *not* bzip2 despite the ``.BZ`` extension; it is a proprietary
chunked stream with two internal LZ modes:

* **Mode 0** (payload[0] == 0): bit-flag LZ.  Flags are consumed LSB-first,
  multi-bit fields are assembled MSB-first.  The first flag group is a single
  byte; subsequent groups are 16-bit little-endian refills.
* **Mode 1** (payload[0] != 0): byte LZ with a control byte per token.  The
  payload has no separate mode byte: its first control byte *is* the byte that
  selects this mode.

A ``.BZ`` file is a sequence of chunks::

    file   = u16le size       # includes the 2 size bytes + payload + more-flag
           payload[size-2]
           u8 more            ; 0 = last chunk, !=0 = more chunks follow

The ``size`` field covers one chunk only, so for a single-chunk file it equals
``filesize - 1`` while a multi-chunk file is longer than its first chunk.  Use
:func:`chunks` to walk the chunk table without decompressing anything.

The decompressed payload for tile sheets is 32,768 bytes of 4-bit planar tile
data followed by 48 bytes of palette (16 entries × B, G, R, 4-bit components).
"""

from __future__ import annotations

from typing import List, NamedTuple, Tuple

from .exceptions import (
    BZError,
    DecodeError,
    InvalidHeaderError,
    TruncatedDataError,
)

__all__ = [
    "BZError",
    "ChunkInfo",
    "chunks",
    "decompress",
    "decompress_file",
    "decompress_with_chunks",
]

#: Chunk payloads are too small to be real if the size field leaves less than
#: this many bytes for the payload.
_MIN_CHUNK_SIZE = 2

#: Mode reported by :class:`ChunkInfo` for a chunk with an empty payload.
MODE_EMPTY = -1
MODE_BIT_FLAG = 0
MODE_BYTE_LZ = 1


class ChunkInfo(NamedTuple):
    """Description of one chunk in a ``.BZ`` stream.

    Attributes
    ----------
    number:
        Zero-based chunk number.
    offset:
        Byte offset of the chunk's ``u16le`` size field within the file.
    size:
        Value of the size field: 2 (for the field itself) plus the payload
        length.  The ``more`` flag lives at ``offset + size``.
    mode:
        :data:`MODE_BIT_FLAG` (0), :data:`MODE_BYTE_LZ` (1) or
        :data:`MODE_EMPTY` (-1) for a chunk without payload.
    more:
        ``True`` when the stream continues with another chunk.
    decompressed_size:
        Bytes this chunk produced.  ``0`` when the chunk table was walked with
        :func:`chunks`, which does not decompress anything.
    """

    number: int
    offset: int
    size: int
    mode: int
    more: bool
    decompressed_size: int = 0


class _BitReader:
    """LSB-first bit reader with MSB-first multi-bit field assembly.

    The first flag group is a single byte; later groups are 16-bit LE refills.
    Every read is bounded by *end*, the byte offset where the current chunk's
    payload stops, so a malformed stream raises
    :class:`~bzfalcom.exceptions.TruncatedDataError` instead of decoding bytes
    belonging to the next chunk.
    """

    __slots__ = ("_data", "_pos", "_end", "_flags", "_left")

    def __init__(self, data: bytes, pos: int, end: int) -> None:
        if pos + 2 > end:
            raise TruncatedDataError(
                f"bit-flag chunk payload ends at {end} before its flag byte"
            )
        self._data = data
        self._pos = pos + 2          # skip mode byte + flag byte
        self._end = end
        self._flags = data[pos + 1]  # first flag byte (8 bits)
        self._left = 8               # bits remaining in current flag group

    def _refill(self) -> None:
        if self._pos + 2 > self._end:
            raise TruncatedDataError(
                "chunk payload ended while refilling bit flags "
                f"(byte {self._pos} of {self._end})"
            )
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
        if self._pos >= self._end:
            raise TruncatedDataError(
                "chunk payload ended while reading a literal byte "
                f"(byte {self._pos} of {self._end})"
            )
        b = self._data[self._pos]
        self._pos += 1
        return b

    def length(self) -> int:
        """Decode a match length from the bit tree.

        Tree::

            1          -> 2
            0 1        -> 3
            0 0 1      -> 4
            0 0 0 1    -> 5
            0 0 0 0 1  -> 6 + 3 bits
            0 0 0 0 0  -> 14 + byte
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
    if offset >= count:
        # No overlap: a single slice copy is enough.
        out.extend(out[src : src + count])
        return
    for i in range(count):
        out.append(out[src + i])


def _payload_byte(data: bytes, i: int, end: int, what: str) -> int:
    """Return ``data[i]`` or raise if it lies outside the chunk payload."""
    if i >= end:
        raise TruncatedDataError(
            f"chunk payload ended before {what} (byte {i} of {end})"
        )
    return data[i]


def _chunk_bit_flag(data: bytes, pos: int, end: int, out: bytearray) -> int:
    """Decode a mode-0 (bit-flag LZ) chunk payload from *pos* to *end*.

    Returns the position of the end-of-chunk marker.
    """
    r = _BitReader(data, pos, end)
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
            offset = ((c & 0x1F) << 8) | _payload_byte(
                data, i, end, "a back-reference offset byte"
            )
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
                count = (
                    ((c & 0x0F) << 8)
                    | _payload_byte(data, i, end, "a long RLE count byte")
                ) + 4
                value = _payload_byte(data, i + 1, end, "a long RLE value byte")
                i += 2
            else:
                # 01 0 nnnn v: short RLE, count = n + 4.
                count = (c & 0x0F) + 4
                value = _payload_byte(data, i, end, "a short RLE value byte")
                i += 1
            out.extend(bytes([value]) * count)

        elif c & 0x20:
            # 001 nnnnn b: long literal run, count = (n<<8)|b.
            count = (
                ((c & 0x1F) << 8)
                | _payload_byte(data, i, end, "a long literal-run count byte")
            )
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


def chunks(data: bytes) -> List[ChunkInfo]:
    """Return the chunk table of a complete ``.BZ`` file.

    Only the headers are read: nothing is decompressed, so this is cheap on
    large files and useful for diagnostics (see ``bzfalcom info``).

    Raises
    ------
    InvalidHeaderError
        If the leading size field is smaller than its own 2 bytes or claims
        more data than the file holds.
    TruncatedDataError
        If a chunk header or its ``more`` flag is missing.
    """
    if len(data) < 2:
        raise InvalidHeaderError(
            f"file too small for size header: {len(data)} byte(s)"
        )

    first_size = data[0] | (data[1] << 8)
    if first_size < _MIN_CHUNK_SIZE:
        raise InvalidHeaderError(
            f"size field {first_size} is smaller than the 2-byte size field"
        )
    if first_size > len(data) - 1:
        raise InvalidHeaderError(
            f"size field {first_size} exceeds the file: "
            f"{len(data) - 1} byte(s) follow the header"
        )

    table: List[ChunkInfo] = []
    pos = 0
    while True:
        if pos + 2 > len(data):
            raise TruncatedDataError(
                f"truncated chunk header at byte {pos} of {len(data)}"
            )
        size = data[pos] | (data[pos + 1] << 8)
        if size < _MIN_CHUNK_SIZE:
            raise InvalidHeaderError(
                f"chunk {len(table)}: size field {size} is smaller than "
                "the 2-byte size field"
            )
        end = pos + size
        if end >= len(data):
            raise TruncatedDataError(
                f"chunk {len(table)}: payload ends at byte {end}, "
                f"past end of file ({len(data)} bytes)"
            )

        body = pos + 2
        more = data[end]
        if body >= end:
            mode = MODE_EMPTY
        elif data[body] == 0:
            mode = MODE_BIT_FLAG
        else:
            mode = MODE_BYTE_LZ
        table.append(ChunkInfo(len(table), pos, size, mode, bool(more)))

        if not more:
            return table
        pos = end + 1


def decompress_with_chunks(data: bytes) -> Tuple[bytes, List[ChunkInfo]]:
    """Decompress a ``.BZ`` file and report per-chunk output sizes.

    Returns
    -------
    (bytes, list[ChunkInfo])
        The concatenated output and the chunk table, where each entry carries
        the number of bytes that chunk produced.
    """
    table = chunks(data)
    out = bytearray()
    result: List[ChunkInfo] = []
    for info in table:
        body = info.offset + 2
        end = info.offset + info.size
        before = len(out)
        if info.mode == MODE_BIT_FLAG:
            _chunk_bit_flag(data, body, end, out)
        elif info.mode == MODE_BYTE_LZ:
            _chunk_byte_lz(data, body, end, out)
        result.append(info._replace(decompressed_size=len(out) - before))
    return bytes(out), result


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
        If a chunk size field is impossible (below 2 or larger than the file).
    TruncatedDataError
        If the stream ends mid-chunk or mid-token.
    DecodeError
        If a token is malformed (bad offset, bad length, …).
    """
    return decompress_with_chunks(data)[0]


def decompress_file(path: str) -> bytes:
    """Read and decompress a ``.BZ`` file from disk."""
    with open(path, "rb") as fh:
        return decompress(fh.read())
