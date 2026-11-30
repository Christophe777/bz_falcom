# Changelog

## 0.2.0

Fixes and tooling on top of the initial release.  Every decoder read is now
bounded by its own chunk, so malformed files raise `TruncatedDataError` instead
of `IndexError` or silently decoding a neighbouring chunk.

### Fixed

- ``decode_file()`` called an unimported ``decompress_file`` and raised
  ``NameError`` for every caller, including the README example.
- Multi-chunk files were rejected by the header check, which required
  ``size == filesize - 1`` even though the field only describes the first
  chunk.  Chunked streams now decode, and their output is concatenated.
- Byte-LZ tokens read past the end of their chunk: a truncated long RLE raised
  ``IndexError`` and a truncated short RLE silently emitted four zero bytes
  taken from the chunk header.
- ``decode_tiles(tile=0)`` divided by zero and ``tile=12`` produced 682
  misaligned "tiles"; unsupported sizes now raise ``ValueError``.
- An out-of-range ``transparent_index`` (e.g. 99) silently produced fully
  opaque tiles; it is now validated against the 16-entry palette.
- ``sheet(cols=0)`` divided by zero, ``assemble_sprite(scale=0)`` leaked a raw
  Pillow error, and a negative tile index silently selected the last tile.
- The CLI wrote the PNG outside its error handling, so a bad output path
  produced a traceback, and ``discover`` exited 0 with no output for a
  mistyped directory.
- ``theme_variants()`` accepted theme 0 and negative numbers.
- Version metadata disagreed (``0.2.0`` in the package, ``0.1.0`` in
  ``pyproject.toml``); the package attribute is now the single source.

### Added

- ``bzfalcom info FILE [--json]``: chunk table (number, offset, mode, sizes),
  decompressed size, tile count and palette hex codes.
- ``bzfalcom tile FILE -i N [-o out.png] [--scale N]``: export one tile.
- ``bzfalcom FILE`` still works — a bare path defaults to the ``sheet``
  command.
- ``chunks()``, ``decompress_with_chunks()`` and ``ChunkInfo`` in
  ``bzfalcom.codec`` for inspecting a stream without decoding it.
- ``palette_indices()``: Pillow-free access to the raw 4-bit index grids.
- ``bzfalcom`` console script, ``pythonpath``/``ruff`` config, and a
  ``.gitignore`` so a fresh clone can run ``pytest`` without installing.
- Test suite expanded from 8 to 117 cases (plus 3 integration cases that skip
  when the original game data is absent), covering both LZ modes, chunk
  tables, truncation, validation and every CLI subcommand.

## 0.1.0 — 2026-11-29

Initial release.

- Decode Falcom ``.BZ`` chunked-LZ graphics (bit-flag LZ + byte LZ modes)
- Decode 4-bit planar tiles (8×8, 16×16, 32×32) with 16-colour palette
- Optional Pillow rendering to PNG sprite sheets
- Command-line entry point: ``python -m bzfalcom FILE``
- Pure standard library; Pillow optional for image output
