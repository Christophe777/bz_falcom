"""Integration tests for the ``bzfalcom`` command line."""

import json
import os
import shutil
import subprocess
import sys

import pytest

from bzfalcom.__main__ import main
from tests.support import chunk, payload_file, short_literal_run


@pytest.fixture()
def bz(tmp_path):
    path = tmp_path / "C_010M.BZ"
    path.write_bytes(payload_file())
    return path


def test_info_text(bz, capsys):
    assert main(["info", str(bz)]) == 0
    out = capsys.readouterr().out
    assert "chunks:       1" in out
    assert "decompressed: 32816" in out
    assert "tiles:        256 x 16x16" in out
    assert "palette:      #FF0000" in out


def test_info_json(bz, capsys):
    assert main(["info", str(bz), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["disk_bytes"] == len(payload_file())
    assert report["decompressed_bytes"] == 32816
    assert report["chunks"][0]["mode"] == "byte-lz"
    assert report["chunks"][0]["decompressed_size"] == 32816
    assert len(report["palette"]) == 16
    assert report["palette"][0] == "#FF0000"


def test_info_missing_file(tmp_path, capsys):
    assert main(["info", str(tmp_path / "nope.BZ")]) == 1
    assert "file not found" in capsys.readouterr().err


def test_info_corrupt_file(tmp_path, capsys):
    path = tmp_path / "bad.BZ"
    path.write_bytes(b"\xff\x00\x00\x00\x00")
    assert main(["info", str(path)]) == 1
    assert "error:" in capsys.readouterr().err


def test_info_non_tile_payload(tmp_path, capsys):
    path = tmp_path / "text.BZ"
    path.write_bytes(chunk(short_literal_run(b"hello")))
    assert main(["info", str(path)]) == 0
    out = capsys.readouterr().out
    assert "decompressed: 5 bytes" in out
    assert "tiles:        0" in out
    assert "(not a tile-sheet payload)" in out


def test_sheet_unknown_extension(bz, tmp_path, capsys):
    assert main(["sheet", str(bz), "-o", str(tmp_path / "out.xyz")]) == 1
    assert "cannot write" in capsys.readouterr().err


def test_sheet_default_columns(bz, tmp_path, capsys):
    out = tmp_path / "sheet.png"
    assert main(["sheet", str(bz), "-o", str(out)]) == 0
    assert out.stat().st_size > 0
    from PIL import Image

    assert Image.open(out).size == (256, 256)
    assert "256 tiles" in capsys.readouterr().out


def test_sheet_legacy_form(bz, tmp_path):
    # ``bzfalcom FILE`` (documented in the changelog) still defaults to sheet.
    out = tmp_path / "legacy.png"
    assert main([str(bz), "-o", str(out)]) == 0
    assert out.exists()


def test_sheet_bad_cols(bz, tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["sheet", str(bz), "-o", str(tmp_path / "x.png"), "--cols", "0"])
    assert exc.value.code == 2


def test_sheet_bad_tile(bz, tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["sheet", str(bz), "-o", str(tmp_path / "x.png"), "-t", "12"])
    assert exc.value.code == 2


def test_sheet_unwritable_output(bz, tmp_path, capsys):
    target = tmp_path / "missing" / "x.png"
    assert main(["sheet", str(bz), "-o", str(target)]) == 1
    assert "cannot write" in capsys.readouterr().err


def test_tile_export(bz, tmp_path, capsys):
    out = tmp_path / "tile.png"
    assert main(["tile", str(bz), "-i", "5", "-o", str(out)]) == 0
    from PIL import Image

    image = Image.open(out)
    assert image.size == (16, 16)
    assert image.getpixel((0, 0)) == (170, 85, 85, 255)
    assert "tile 5" in capsys.readouterr().out


def test_tile_scale(bz, tmp_path):
    out = tmp_path / "tile2x.png"
    assert main(["tile", str(bz), "-i", "5", "-o", str(out), "--scale", "2"]) == 0
    from PIL import Image

    assert Image.open(out).size == (32, 32)


def test_tile_index_out_of_range(bz, tmp_path, capsys):
    assert main(["tile", str(bz), "-i", "300", "-o", str(tmp_path / "x.png")]) == 2
    assert "out of range" in capsys.readouterr().err


def test_sprite(bz, tmp_path, capsys):
    out = tmp_path / "sprite.png"
    assert (
        main(
            [
                "sprite",
                str(bz),
                "-o",
                str(out),
                "--tl",
                "0",
                "--tr",
                "1",
                "--bl",
                "2",
                "--br",
                "3",
            ]
        )
        == 0
    )
    from PIL import Image

    assert Image.open(out).size == (32, 32)
    assert "32x32" in capsys.readouterr().out


def test_sprite_bad_index(bz, tmp_path, capsys):
    code = main(
        [
            "sprite",
            str(bz),
            "-o",
            str(tmp_path / "x.png"),
            "--tl",
            "0",
            "--tr",
            "1",
            "--bl",
            "2",
            "--br",
            "999",
        ]
    )
    assert code == 1
    assert "out of range" in capsys.readouterr().err


def test_discover_missing_directory(tmp_path, capsys):
    assert main(["discover", str(tmp_path / "nope")]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_discover_empty_directory(tmp_path, capsys):
    assert main(["discover", str(tmp_path)]) == 1
    assert "no C_*/B_*.BZ" in capsys.readouterr().err


def test_discover_theme(tmp_path, capsys):
    (tmp_path / "CHR").mkdir()
    (tmp_path / "CHR" / "C_010M.BZ").write_bytes(b"\x02\x00\x00")
    (tmp_path / "BG").mkdir()
    (tmp_path / "BG" / "B_010S.BZ").write_bytes(b"\x02\x00\x00")
    assert main(["discover", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Theme 1:" in out
    assert "CHR: M=C_010M.BZ" in out
    assert "BG: S=B_010S.BZ" in out


def test_module_legacy_invocation(bz, tmp_path):
    # Run the real entry point, not main(), so argv handling is covered.
    out = tmp_path / "module.png"
    src = os.path.join(os.path.dirname(__file__), "..", "src")
    env = dict(os.environ, PYTHONPATH=src)
    proc = subprocess.run(
        [sys.executable, "-m", "bzfalcom", str(bz), "-o", str(out)],
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert out.exists()


def test_console_script_installed():
    candidates = [
        shutil.which("bzfalcom"),
        os.path.join(os.path.dirname(sys.executable), "bzfalcom"),
    ]
    script = next((c for c in candidates if c and os.path.exists(c)), None)
    if script is None:
        pytest.skip("console script not installed in this environment")
    proc = subprocess.run([script, "--help"], capture_output=True, text=True)
    assert proc.returncode == 0
    assert "sheet" in proc.stdout
