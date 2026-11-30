"""Unit tests for :mod:`bzfalcom.codec`."""

import os

import pytest

from bzfalcom.codec import (
    MODE_BIT_FLAG,
    MODE_BYTE_LZ,
    MODE_EMPTY,
    BZError,
    DecodeError,
    InvalidHeaderError,
    TruncatedDataError,
    chunks,
    decompress,
    decompress_file,
    decompress_with_chunks,
)
from tests.support import (
    back_ref,
    bz_file,
    chunk,
    literal_run,
    long_rle,
    make_payload,
    mode0_literals,
    payload_file,
    short_literal_run,
    short_rle,
)

# Optional: point at the original game data for an integration test.
_ORIGINAL_SOFT = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "TLM test", "Original soft"
)


def _original_map(path: str):
    """Return a path inside Original soft if it exists, else None."""
    full = os.path.join(_ORIGINAL_SOFT, path)
    return full if os.path.isfile(full) else None


class TestHeaderValidation:
    """The leading size field must describe the first chunk."""

    def test_too_short(self):
        with pytest.raises(InvalidHeaderError):
            decompress(b"\x00")

    def test_size_below_header(self):
        # A size field smaller than its own 2 bytes cannot describe a chunk.
        with pytest.raises(InvalidHeaderError):
            decompress(b"\x01\x00" + b"\x00" * 4)

    def test_wrong_size(self):
        # u16le size = 5 but file is 5 bytes (at most 4 can follow the header)
        with pytest.raises(InvalidHeaderError):
            decompress(b"\x05\x00\x00\x00\x00")

    def test_size_field_is_first_chunk_size(self):
        # Single chunk: size == filesize - 1.
        data = payload_file()
        assert len(chunks(data)) == 1
        assert data[0] | (data[1] << 8) == len(data) - 1


class TestChunkTable:
    """``chunks()`` walks headers without decompressing."""

    def test_empty_chunk(self):
        table = chunks(b"\x02\x00\x00")
        assert len(table) == 1
        assert table[0].number == 0
        assert table[0].size == 2
        assert table[0].mode == MODE_EMPTY
        assert table[0].more is False
        assert table[0].decompressed_size == 0

    def test_two_chunks(self):
        first = chunk(short_literal_run(b"AB"), more=True)
        second = chunk(short_literal_run(b"CD"))
        table = chunks(bz_file(first, second))

        assert [c.number for c in table] == [0, 1]
        assert [c.offset for c in table] == [0, len(first)]
        assert [c.mode for c in table] == [MODE_BYTE_LZ, MODE_BYTE_LZ]
        assert [c.more for c in table] == [True, False]

    def test_bit_flag_chunk_mode(self):
        table = chunks(chunk(bytes([0x00, 0x06, 0x42, 0x00])))
        assert table[0].mode == MODE_BIT_FLAG

    def test_truncated_after_more_flag(self):
        # A chunk that promises a successor, with nothing after it.
        data = chunk(short_literal_run(b"A"), more=True)
        with pytest.raises(TruncatedDataError):
            chunks(data)


class TestBitFlagMode:
    """Mode-0 (bit-flag LZ) decoding."""

    def test_literal_then_end(self):
        # payload: mode=0, flag=0x06, literal=0x42, offset byte=0x00 (end marker)
        # Flag 0x06: bit0=0→literal, bit1=1→not literal, bit2=1→13-bit offset,
        # bits 3-7=00000 → offset high nibble=0, then offset byte=0x00 → offset=0→end
        payload = bytes([0x00, 0x06, 0x42, 0x00])
        data = chunk(payload)
        assert decompress(data) == b"\x42"

    def test_many_literals_across_refills(self):
        # 40 literals exhaust the 8-bit first group and two 16-bit refills.
        values = list(range(40))
        assert decompress(chunk(mode0_literals(values))) == bytes(values)

    def test_chunk_does_not_read_past_its_end(self):
        # Unterminated bit stream followed by a perfectly valid chunk: the
        # decoder must stop at this chunk's boundary instead of consuming the
        # next chunk's header as payload.
        broken = chunk(bytes([0x00, 0x00]))
        good = chunk(short_literal_run(b"OK"))
        with pytest.raises(TruncatedDataError):
            decompress(bz_file(broken, good))


class TestByteLzMode:
    """Mode-1 (byte LZ) decoding."""

    def test_literal_runs(self):
        data = payload_file()
        assert decompress(data) == make_payload()

    def test_short_and_long_rle(self):
        payload = short_literal_run(b"AB") + short_rle(ord("z"), 6) + long_rle(
            ord("y"), 300
        )
        # payload[0] is the short literal-run control byte (0x02) → byte LZ.
        expected = b"AB" + b"z" * 6 + b"y" * 300
        assert decompress(chunk(payload)) == expected

    def test_back_reference_with_overlap(self):
        payload = short_literal_run(b"AB") + back_ref(2, 6)
        assert decompress(chunk(payload)) == b"ABABABAB"

    def test_back_reference_chain(self):
        payload = (
            short_literal_run(b"abc")
            + back_ref(3, 4)
            + bytes([0x60 | 5])  # chain: 5 more bytes from the same source
        )
        expected = b"abc" + b"abcabcabc"[:9]
        assert decompress(chunk(payload)) == expected

    def test_offset_beyond_output(self):
        payload = short_literal_run(b"x") + back_ref(0x100, 4)
        with pytest.raises(DecodeError):
            decompress(chunk(payload))


class TestTruncation:
    """Streams that end mid-token must raise TruncatedDataError, not IndexError."""

    def test_empty_chunk_produces_nothing(self):
        assert decompress(b"\x02\x00\x00") == b""

    def test_payload_cut_off(self):
        # payload: mode=0, flag=0x06, literal=0x42 — the offset byte is missing.
        payload = bytes([0x00, 0x06, 0x42])
        with pytest.raises(TruncatedDataError):
            decompress(chunk(payload))

    def test_long_rle_cut_off(self):
        # 01 1 nnnn: the count and value bytes are missing.
        with pytest.raises(TruncatedDataError):
            decompress(chunk(bytes([0x50])))

    def test_short_rle_value_cut_off(self):
        # Previously read the chunk header's own bytes and emitted four zeros.
        with pytest.raises(TruncatedDataError):
            decompress(chunk(bytes([0x40])))

    def test_back_reference_offset_cut_off(self):
        with pytest.raises(TruncatedDataError):
            decompress(chunk(bytes([0x81])))

    def test_long_literal_run_overruns_chunk(self):
        payload = bytes([0x20 | 0x00, 0x10]) + b"short"  # claims 16 bytes
        with pytest.raises(TruncatedDataError):
            decompress(chunk(payload))

    def test_truncated_chunk_payload(self):
        # First chunk is valid; the second claims 12 bytes but the file ends
        # before its payload (and before its more flag).
        first = chunk(short_literal_run(b"A"), more=True)
        data = first + b"\x0c\x00" + b"\x00" * 3
        with pytest.raises(TruncatedDataError):
            decompress(data)


class TestMultiChunk:
    """Chunked streams concatenate their output."""

    def test_two_chunks(self):
        first = chunk(short_literal_run(b"AB"), more=True)
        second = chunk(short_literal_run(b"CD"))
        assert decompress(bz_file(first, second)) == b"ABCD"

    def test_empty_chunk_between_payloads(self):
        first = chunk(short_literal_run(b"AB"), more=True)
        empty = chunk(b"", more=True)
        last = chunk(short_literal_run(b"CD"))
        assert decompress(bz_file(first, empty, last)) == b"ABCD"

    def test_chunk_sizes_are_reported(self):
        first = chunk(short_literal_run(b"AB"), more=True)
        second = chunk(literal_run(b"c" * 5000))
        raw, table = decompress_with_chunks(bz_file(first, second))
        assert raw == b"AB" + b"c" * 5000
        assert [c.decompressed_size for c in table] == [2, 5000]


class TestOriginalFiles:
    """Integration test against the original game data, if available."""

    def test_decompress_all_theme_tiles(self):
        found = 0
        for theme in range(1, 6):
            for kind in ("S", "M"):
                for prefix in ("C_0%d0%s.BZ", "B_0%d0%s.BZ"):
                    path = _original_map(
                        ("CHR" if prefix.startswith("C_") else "BG")
                        + "/"
                        + prefix % (theme, kind)
                    )
                    if path is None:
                        continue
                    found += 1
                    raw = decompress_file(path)
                    # Every tile sheet decompresses to 32,768 pixels + 48 palette
                    assert len(raw) == 32816, (
                        f"{path}: expected 32816 bytes, got {len(raw)}"
                    )
                    with open(path, "rb") as fh:
                        raw2, table = decompress_with_chunks(fh.read())
                    assert raw2 == raw
                    assert sum(c.decompressed_size for c in table) == len(raw)
        if not found:
            pytest.skip("Original soft/ not available")


def test_bz_error_is_the_base_class():
    for exc in (DecodeError, InvalidHeaderError, TruncatedDataError):
        assert issubclass(exc, BZError)
