# Topcon `.ldp` firmware decompressor

A small, dependency-free decoder for the LZ-compressed `.ldp` **main firmware** images used by
Topcon **GMSX** and **GRS‑1** GNSS receivers (and likely other related legacy Topcon/Javad units).
It turns a `.ldp` into the raw PowerPC **load records** the bootloader writes to flash/RAM.

This is an **interoperability / repair** tool. It documents and decodes a proprietary container
format so owners of discontinued hardware can inspect and service their own equipment. It contains
**no vendor firmware** — bring your own `.ldp`.

```sh
python3 decode_ldp.py input.ldp output.bin
```

The decoder verifies the container CRC, decodes the bitstream in a single forward pass, validates
the load-record chain, and writes the decoded image.

## Format

### Container header (big-endian)
| Offset | Size | Meaning |
| ---: | ---: | --- |
| `0x0C` | 4 | Compressed file size (equals the file length). |
| `0x10` | 4 | CRC‑32 over the whole file with these 4 bytes treated as zero. |
| `0x46` | — | Start of the compressed bitstream (bit 560), read **MSB‑first**. |

The CRC‑32 is the "MSB‑first / un‑reflected" variant: polynomial `0x04C11DB7`, initial value `0`,
no input/output reflection, final XOR `0`, computed over the file with bytes `0x10..0x13` zeroed.

### Bitstream
Reading one bit at a time, MSB‑first, from bit 560:

- A **`1`** bit introduces a single **literal**: the next 8 bits are one output byte.
- A **`0`** bit introduces a **match**: a *length* field, then a *gap* field.

Both fields are the same self‑delimiting exponential code — a run of zero bits terminated by a
one bit, where the number of leading zeros selects the width of the fixed payload that follows:

| Field | Leading zeros | Payload width | Decoded value |
| --- | :---: | :---: | --- |
| Length | `q` | `2 + q` | `4·2^q − 1 + payload`  (minimum 3) |
| Gap | `g` | `4 + 2g` | `16·(4^g − 1)/3 + payload` |

- If `gap == 15`, the token is a **raw block**: copy the next `length` bytes verbatim from the
  bitstream (byte‑unaligned).
- Otherwise it is a **back‑reference**: copy `length` bytes to output position `p` from
  `p − gap − length`. The gap is the distance from the **end** of the source run to the **start**
  of the destination, so `gap == 0` means the source and destination are adjacent (classic
  run‑length / overlap copy). Observed gap payloads use widths 4, 6, 8, 10, 12 and 14 bits.

The very first token is a 20‑byte raw block whose payload begins at bit 573. The stream ends with
a short run of zero padding bits after the final token.

### Decoded image: load records
The decoded bytes are a chain of records, each:

```
u32 big-endian  payload size
u32 big-endian  load address
<payload bytes>
```

A record with size `0` terminates the chain. Typical layout:

| Record | Address | Notes |
| --- | --- | --- |
| Main segment | `0xFC020000` | the PowerPC firmware image |
| Second segment | `0xFFFE0000` | small (e.g. 0x1E0 bytes) |
| Terminal | `0x00002000` | size 0 |

## Verified against

| Image | Decoded bytes | Container CRC | SHA‑256 of decoded output |
| --- | ---: | --- | --- |
| GMSX main | 2,440,464 | `6A6F2A54` | `90637abb9ceb0585582021013482c1c619510c8838f8fa9e64bb223d5d4ff958` |
| GRS‑1 main | 2,461,236 | `078A4554` | `a2e53c698180c6ef3bd1496abd0488462515ab1388cd134a97c400432fb19be5` |

A good sanity check on a successful decode: the newlib `strerror` table appears intact — the 1,120
bytes from `Not supported` through `Virtual circuit is gone` (including `Destination address
required`, `Network interface is not configured`, `Software caused connection abort`) are identical
across builds.

## Notes / provenance
The format was recovered by black‑box reverse engineering of two publicly distributed firmware
images; no vendor tools, source, or documentation were used. The container is a straightforward
length‑first LZ with a unified exponential length/distance code and an escape for raw blocks.

## License
MIT — see [LICENSE](LICENSE).
