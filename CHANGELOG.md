# Changelog

## 0.1.0 — 2026-11-29

Initial release.

- Decode Falcom ``.BZ`` chunked-LZ graphics (bit-flag LZ + byte LZ modes)
- Decode 4-bit planar tiles (8×8, 16×16, 32×32) with 16-colour palette
- Optional Pillow rendering to PNG sprite sheets
- Command-line entry point: ``python -m bzfalcom FILE``
- Pure standard library; Pillow optional for image output
