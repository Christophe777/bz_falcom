"""Unit tests for :mod:`bzfalcom.graphics`."""

import os

import pytest

from bzfalcom import graphics
from bzfalcom.graphics import (
    PALETTE_BYTES,
    PALETTE_ENTRIES,
    PIXEL_BYTES,
    assemble_sprite,
    cell_code_to_tile,
    decode_file,
    decode_tiles,
    palette_from_bytes,
    palette_indices,
    palette_to_rgba,
    sheet,
    theme_variants,
)
from tests.support import make_payload, payload_file

requires_pillow = pytest.mark.skipif(
    not graphics._HAS_PILLOW, reason="Pillow is not installed"
)

_ORIGINAL_SOFT = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "TLM test", "Original soft"
)


def _original_map(path: str):
    full = os.path.join(_ORIGINAL_SOFT, path)
    return full if os.path.isfile(full) else None


class TestPalette:
    """Palette parsing from the 48-byte trailer."""

    def test_all_black(self):
        palette = bytes([0] * PALETTE_BYTES)
        colors = palette_from_bytes(b"\x00" * PIXEL_BYTES + palette)
        assert len(colors) == PALETTE_ENTRIES
        assert all(c == (0, 0, 0) for c in colors)

    def test_known_values(self):
        # First entry: B=0x00, R=0x07, G=0x00 → scaled (0x07*17, 0, 0) = (119, 0, 0)
        palette = bytearray(PALETTE_BYTES)
        palette[0] = 0x00  # B
        palette[1] = 0x07  # R
        palette[2] = 0x00  # G
        colors = palette_from_bytes(b"\x00" * PIXEL_BYTES + bytes(palette))
        assert colors[0] == (119, 0, 0)

    def test_scaling(self):
        # 4-bit components are scaled by 17, not shifted by 4.
        palette = bytearray(PALETTE_BYTES)
        palette[0:3] = bytes([0x0F, 0x0F, 0x0F])
        assert palette_from_bytes(b"\x00" * PIXEL_BYTES + bytes(palette))[0] == (
            255,
            255,
            255,
        )

    def test_too_short(self):
        with pytest.raises(ValueError):
            palette_from_bytes(b"\x00" * (PIXEL_BYTES + PALETTE_BYTES - 1))

    def test_rgba_alpha(self):
        colors = palette_to_rgba(make_payload(), alpha=128)
        assert colors == [(*rgb, 128) for rgb in palette_from_bytes(make_payload())]

    def test_rgba_alpha_out_of_range(self):
        with pytest.raises(ValueError):
            palette_to_rgba(make_payload(), alpha=256)
        with pytest.raises(ValueError):
            palette_to_rgba(make_payload(), alpha=-1)


class TestPaletteIndices:
    """Pillow-free decoding of the raw index grids."""

    def test_tile_counts(self):
        assert len(palette_indices(make_payload(), tile=8)) == 1024
        assert len(palette_indices(make_payload(), tile=16)) == 256
        assert len(palette_indices(make_payload(), tile=32)) == 64

    def test_grid_content(self):
        grids = palette_indices(make_payload(tile=16), tile=16)
        for index, grid in enumerate(grids):
            assert len(grid) == 16 * 16
            assert set(grid) == {index % PALETTE_ENTRIES}

    def test_values_stay_in_range(self):
        for grid in palette_indices(make_payload(tile=16), tile=16):
            assert max(grid) <= 15

    @pytest.mark.parametrize("tile", [0, 1, 12, 24, 33, 64, -16])
    def test_bad_tile_size(self, tile):
        with pytest.raises(ValueError, match="tile size"):
            palette_indices(make_payload(), tile=tile)

    def test_short_data(self):
        with pytest.raises(ValueError, match="too short"):
            palette_indices(b"\x00" * (PIXEL_BYTES - 1))


class TestTileDecode:
    """Tile decoding produces the right count, geometry and colours."""

    def test_synthetic_all_zero(self):
        # All-zero tiles → palette index 0 everywhere.
        data = b"\x00" * (PIXEL_BYTES + PALETTE_BYTES)
        assert len(decode_tiles(data, tile=16, transparent_index=15)) == 256

    def test_counts_per_tile_size(self):
        assert len(decode_tiles(make_payload(), tile=8)) == 1024
        assert len(decode_tiles(make_payload(), tile=32)) == 64

    @requires_pillow
    def test_palette_index_maps_to_colour(self):
        tiles = decode_tiles(make_payload(tile=16), tile=16)
        # Palette entry 5 = (R 10, G 5, B 5) → (170, 85, 85)
        assert tiles[5].getpixel((0, 0)) == (170, 85, 85, 255)
        assert tiles[5].getpixel((15, 15)) == (170, 85, 85, 255)

    @requires_pillow
    def test_transparent_index(self):
        tiles = decode_tiles(make_payload(tile=16), tile=16, transparent_index=15)
        assert tiles[15].getpixel((0, 0)) == (0, 0, 0, 0)
        assert tiles[14].getpixel((0, 0))[3] == 255
        # None keeps every palette index opaque.
        opaque = decode_tiles(make_payload(tile=16), tile=16, transparent_index=None)
        assert opaque[15].getpixel((0, 0))[3] == 255

    @pytest.mark.parametrize("tile", [0, 12, 64, "16", 16.0, True])
    def test_bad_tile_size(self, tile):
        with pytest.raises(ValueError, match="tile size"):
            decode_tiles(make_payload(), tile=tile)

    @pytest.mark.parametrize("index", [-1, 16, 99, "15", 1.5])
    def test_bad_transparent_index(self, index):
        with pytest.raises(ValueError, match="transparent_index"):
            decode_tiles(make_payload(), transparent_index=index)

    def test_short_data(self):
        with pytest.raises(ValueError, match="too short"):
            decode_tiles(b"\x00" * (PIXEL_BYTES - 1))

    def test_decode_file(self, tmp_path):
        # Regression: decode_file() called an unimported decompress_file.
        path = tmp_path / "C_010M.BZ"
        path.write_bytes(payload_file())
        assert len(decode_file(str(path), tile=16)) == 256

    def test_original_theme1_bg_m(self):
        path = _original_map("BG/B_010M.BZ")
        if path is None:
            pytest.skip("Original soft/ not available")
        assert len(decode_file(path, tile=16, transparent_index=15)) == 256


@requires_pillow
class TestSheet:
    """Sprite-sheet packing."""

    def test_layout(self):
        tiles = decode_tiles(make_payload(), tile=16)
        assert sheet(tiles[:3], cols=2).size == (32, 32)
        assert sheet(tiles[:4], cols=1).size == (16, 64)

    def test_empty(self):
        with pytest.raises(ValueError, match="no tiles"):
            sheet([])

    @pytest.mark.parametrize("cols", [0, -1, 1.0, "2", True])
    def test_bad_cols(self, cols):
        tiles = decode_tiles(make_payload(), tile=16)
        with pytest.raises(ValueError, match="cols"):
            sheet(tiles, cols=cols)

    def test_mixed_tile_sizes(self):
        sixteen = decode_tiles(make_payload(), tile=16)
        eight = decode_tiles(make_payload(), tile=8)
        with pytest.raises(ValueError, match="tile 1"):
            sheet([sixteen[0], eight[0]])


@requires_pillow
class TestSprite:
    """Unit/leader sprite assembly."""

    def test_sizes(self):
        tiles = decode_tiles(make_payload(), tile=16)
        assert assemble_sprite(tiles, 0, 1, 2, 3).size == (32, 32)
        assert assemble_sprite(tiles, 0, 1, 2, 3, scale=2).size == (64, 64)

    def test_quadrant_order(self):
        tiles = decode_tiles(make_payload(), tile=16)
        sprite = assemble_sprite(tiles, 1, 2, 3, 4)
        assert sprite.getpixel((0, 0)) == tiles[1].getpixel((0, 0))
        assert sprite.getpixel((16, 0)) == tiles[2].getpixel((0, 0))
        assert sprite.getpixel((0, 16)) == tiles[3].getpixel((0, 0))
        assert sprite.getpixel((16, 16)) == tiles[4].getpixel((0, 0))

    @pytest.mark.parametrize("scale", [0, -1, 1.5, "2", True])
    def test_bad_scale(self, scale):
        tiles = decode_tiles(make_payload(), tile=16)
        with pytest.raises(ValueError, match="scale"):
            assemble_sprite(tiles, 0, 1, 2, 3, scale=scale)

    @pytest.mark.parametrize("index", [-1, 256, 999, "0", None])
    def test_bad_index(self, index):
        tiles = decode_tiles(make_payload(), tile=16)
        with pytest.raises(IndexError):
            assemble_sprite(tiles, index, 1, 2, 3)


class TestCellCode:
    """Map cell code → BG tile index."""

    @pytest.mark.parametrize(
        "code,tile", [(0, 0), (0x14, 20), (0x70, 112), (0xFF, 255)]
    )
    def test_mapping(self, code, tile):
        assert cell_code_to_tile(code) == tile

    @pytest.mark.parametrize("code", [-1, 256, 20.0, "20", True])
    def test_bad_code(self, code):
        with pytest.raises(ValueError):
            cell_code_to_tile(code)


class TestWithoutPillow:
    """The library still decodes tiles when Pillow is absent."""

    def test_decode_tiles_returns_raw_pixels(self, monkeypatch):
        monkeypatch.setattr(graphics, "_HAS_PILLOW", False)
        tiles = decode_tiles(make_payload(), tile=16, transparent_index=15)
        assert len(tiles) == 256
        assert len(tiles[0]) == 16 * 16
        assert tiles[5][0] == (170, 85, 85, 255)
        assert tiles[15][0] == (0, 0, 0, 0)

    def test_sheet_requires_pillow(self, monkeypatch):
        monkeypatch.setattr(graphics, "_HAS_PILLOW", False)
        with pytest.raises(RuntimeError, match="Pillow"):
            sheet([1, 2])

    def test_assemble_sprite_requires_pillow(self, monkeypatch):
        monkeypatch.setattr(graphics, "_HAS_PILLOW", False)
        with pytest.raises(RuntimeError, match="Pillow"):
            assemble_sprite([1], 0, 0, 0, 0)


class TestThemeVariants:
    """Discovery of CHR/BG variants on disk."""

    @pytest.fixture()
    def tree(self, tmp_path):
        (tmp_path / "CHR").mkdir()
        (tmp_path / "BG").mkdir()
        for name in ("C_010M.BZ", "C_010L2.BZ"):
            (tmp_path / "CHR" / name).write_bytes(b"\x02\x00\x00")
        (tmp_path / "BG" / "B_010S.BZ").write_bytes(b"\x02\x00\x00")
        return tmp_path

    def test_finds_variants(self, tree):
        found = theme_variants(tree, 1)
        assert sorted(found["chr"]) == ["L2", "M"]
        assert sorted(found["bg"]) == ["S"]

    def test_missing_theme(self, tree):
        assert theme_variants(tree, 2) == {"chr": {}, "bg": {}}

    def test_flat_directory(self, tmp_path):
        (tmp_path / "C_040S.BZ").write_bytes(b"\x02\x00\x00")
        assert sorted(theme_variants(tmp_path, 4)["chr"]) == ["S"]

    @pytest.mark.parametrize("theme", [0, -1, 100, 1.0, "1", True])
    def test_bad_theme(self, tree, theme):
        with pytest.raises(ValueError, match="theme"):
            theme_variants(tree, theme)
