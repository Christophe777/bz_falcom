# bzfalcom

Decoder for Falcom's proprietary `.BZ` chunked-LZ graphics format, used in
**Lord Monarch Online** (`DS7E_WIN.EXE`, 1997, freeware) and other Nihon Falcom
titles.

This library reverse-engineers and decompresses `.BZ` files, decodes the
embedded 4-bit planar tiles and 16-colour palette, and optionally renders them
to PNG via Pillow.  It also includes helpers for assembling Falcom unit/leader
sprites (which are stored as 2×2 tile blocks) and for discovering theme variants.

## Format summary

A `.BZ` file is **not bzip2** despite the extension.  It is a proprietary
chunked-LZ stream:

```
file   = u16le size       ; counts the 2 size bytes + payload + more-flag
         payload[size-2]
         u8 more          ; 0 = last chunk, !=0 = more chunks follow
```

The `size` field covers **one chunk**, so a single-chunk file has
`size == filesize - 1` while a multi-chunk stream is longer than its first
chunk.  Use `bzfalcom info` or `chunks()` to walk the chunk table without
decompressing anything.

Each chunk payload begins with a mode byte:

* `payload[0] == 0` — **bit-flag LZ** (LSB-first flags, MSB-first fields)
* `payload[0] != 0` — **byte LZ** with a control byte per token; the first
  control byte doubles as the mode byte

The decompressed tile section is 32,768 bytes: 4 bitplanes per tile, planar
layout, followed by a 48-byte palette (16 entries × B,R,G, 4-bit components).

### Tile geometry

Falcom `.BZ` graphics sheets contain **256 tiles of 16×16 pixels** each
(1,024 tiles of 8×8 or 64 tiles of 32×32 fill the same 32 KiB).
Tile index = map cell code for BG sheets (`(family << 4) | variant`).

### Sprite assembly (units / leaders)

Unit and leader sprites are **not** single tiles.  They are four tiles
assembled into a 32×32 figure, then scaled down for display:

```
[TL][TR]
[BL][BR]
```

Use `assemble_sprite` to combine tiles:

```python
from bzfalcom import decompress_file, decode_tiles, assemble_sprite

tiles = decode_tiles(decompress_file("C_010L2.BZ"), tile=16, transparent_index=15)

# Green king facing front, move 1 (tiles 152-155), scaled 2× → 64×64
king = assemble_sprite(tiles, 152, 153, 154, 155, scale=2)
king.save("green_king_front.png")
```

### Theme variants

Each theme number (1–5) has its own CHR and BG `.BZ` files:

| Theme | Name | CHR file pattern | BG file pattern |
|-------|------|-----------------|-----------------|
| 1 | Lord Monarch Night (medieval) | `C_010{S,M,L1-L4}.BZ` | `B_010{S,M,L}.BZ` |
| 2 | China Wars | `C_020{...}.BZ` | `B_020{...}.BZ` |
| 3 | Food Panic2 | `C_030{...}.BZ` | `B_030{...}.BZ` |
| 4 | Future Wars 4997 (futuristic) | `C_040{...}.BZ` | `B_040{...}.BZ` |
| 5 | Fantasy Pastel2 | `C_050{...}.BZ` | `B_050{...}.BZ` |

Theme number ×10 gives the file prefix (theme 1 → `010`, theme 4 → `040`).

Use `theme_variants` or `decode_theme` to scan and decode all variants for a
theme.

## Installation

```bash
pip install bzfalcom
```

With optional image rendering:

```bash
pip install bzfalcom[pillow]
```

This also installs the `bzfalcom` console script; `python -m bzfalcom` works
without it.

## Quick start

```python
from bzfalcom import decompress_file, decode_tiles

# Decompress a .BZ file to raw bytes
raw = decompress_file("resources/CHR/C_010M.BZ")

# Decode the 256 16x16 tiles (index 15 is the transparency key for units)
tiles = decode_tiles(raw, tile=16, transparent_index=15)

# Save a sprite sheet (requires Pillow)
from bzfalcom import sheet
sheet(tiles, cols=16).save("chr_m.png")

# Assemble a unit/leader sprite from 4 tiles (TL/TR/BL/BR)
from bzfalcom import assemble_sprite
king = assemble_sprite(tiles, 152, 153, 154, 155, scale=1)
king.save("king.png")
```

Inspect a file before decoding it — chunk layout, output size and palette:

```python
from bzfalcom import chunks, palette_from_bytes, decompress_file

for chunk in chunks(open("C_010M.BZ", "rb").read()):
    print(chunk.number, chunk.mode, chunk.size, chunk.more)

raw = decompress_file("C_010M.BZ")
print([f"#{r:02X}{g:02X}{b:02X}" for r, g, b in palette_from_bytes(raw)])
```

Need the pixels without Pillow?  `palette_indices()` returns one row-major
index grid per tile:

```python
from bzfalcom import palette_indices

grid = palette_indices(raw, tile=16)[152]      # 256 palette indices
print(grid[:16])                               # first row of tile 152
```

## Library reference

### `bzfalcom.codec`

- `decompress(data: bytes) -> bytes` — decompress a `.BZ` byte string
- `decompress_file(path: str) -> bytes` — read and decompress a `.BZ` file
- `decompress_with_chunks(data) -> (bytes, list[ChunkInfo])` — decompress and
  report how many bytes each chunk produced
- `chunks(data) -> list[ChunkInfo]` — walk the chunk table without decompressing
- `ChunkInfo` — `number`, `offset`, `size`, `mode` (0 bit-flag, 1 byte LZ,
  -1 empty), `more`, `decompressed_size`

### `bzfalcom.graphics`

- `decode_tiles(data, tile=16, transparent_index=None) -> list[PIL.Image.Image]`
- `decode_file(path, tile=16, transparent_index=None) -> list[PIL.Image.Image]`
- `palette_indices(data, tile=16) -> list[bytes]` — raw index grids, no Pillow
- `palette_from_bytes(data) -> list[tuple[int,int,int]]` — 16 RGB triples
- `palette_to_rgba(data, alpha=255) -> list[tuple[int,int,int,int]]` — 16 RGBA quads
- `assemble_sprite(tiles, tl, tr, bl, br, scale=1) -> PIL.Image.Image`
- `cell_code_to_tile(code: int) -> int` — map cell code → BG tile index
- `sheet(tiles, cols=16) -> PIL.Image.Image` — sprite-sheet packing
- `theme_variants(directory, theme) -> dict` — discover available variants
- `decode_theme(directory, theme, tile=16, transparent_index=15) -> dict` — decode all variants

`tile` must be 8, 16 or 32, and `transparent_index` (when given) must be 0–15;
anything else raises `ValueError` naming the parameter instead of quietly
producing a differently shaped sheet.

### Exceptions

- `BZError` — base error
- `InvalidHeaderError` — a chunk size field is impossible for the file
- `TruncatedDataError` — stream ended mid-chunk or mid-token
- `DecodeError` — malformed token (back-reference before the start of output)

## CLI

```bash
# Decode a .BZ file to a sprite sheet
bzfalcom sheet C_010M.BZ -o chr_m.png -t 16 --cols 16

# Assemble a 4-tile sprite (green king front, move 1)
bzfalcom sprite C_010L2.BZ -o king.png -t 16 \
    --tl 152 --tr 153 --bl 154 --br 155 --scale 2

# Export a single tile, optionally upscaled
bzfalcom tile C_010L2.BZ -i 152 -o tile152.png --scale 4

# Chunk table, output size and palette (add --json for scripts)
bzfalcom info C_010M.BZ
bzfalcom info C_010M.BZ --json

# Discover available themes in a folder
bzfalcom discover /path/to/Original\ soft
```

`python -m bzfalcom …` accepts exactly the same arguments.  A bare file name
without a command still means `sheet`, so the historical
`python -m bzfalcom FILE.BZ` form keeps working.

## Development

```bash
pip install -e ".[dev]"
python -m pytest
```

## Reverse-engineering notes

The format was recovered from `DS7E_WIN.EXE` by static analysis.  Key findings:

* `.BZ` is **not related to bzip2** — `bz2.decompress()` fails on all files.
* The leading `u16le size` is the first chunk's size: it equals `filesize - 1`
  for every single-chunk theme tile file, and is smaller for multi-chunk streams.
* Decompressed graphics payload = 32,768 pixel bytes (256 tiles × 128 bytes)
  + 48-byte palette trailer.
* Palette entries are (B,R,G) with 4-bit components; the original loader
  shifts left by 4 (`<< 4`) to get 0–255.
* Tile pixel data is 4-bit planar: plane `p` contributes bit `1 << p`.
* The EXE accesses tile descriptors at `0x434534 + code * 56 + offset`.
* Map cell code `(family << 4) \| variant` maps directly to BG tile index.

## License

This code is MIT, Falcom keeps its full copyright on the proprietary algorithm. See `LICENSE`.
