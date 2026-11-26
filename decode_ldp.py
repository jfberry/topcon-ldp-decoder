#!/usr/bin/env python3
"""Decode the load records in a Topcon GMSX or GRS-1 main firmware file."""

import argparse
import hashlib
import struct
from pathlib import Path


STREAM_START = 0x46


def container_crc(data):
    """MSB-first CRC-32, initial value and final XOR zero, field 0x10 zeroed."""
    table = []
    for byte in range(256):
        value = byte << 24
        for _ in range(8):
            polynomial = 0x04C11DB7 if value & 0x80000000 else 0
            value = ((value << 1) & 0xFFFFFFFF) ^ polynomial
        table.append(value)

    crc = 0
    view = memoryview(data)
    for section in (view[:0x10], bytes(4), view[0x14:]):
        for byte in section:
            crc = ((crc << 8) & 0xFFFFFFFF) ^ table[(crc >> 24) ^ byte]
    return crc


class BitReader:
    def __init__(self, data):
        self.data = data
        self.pos = STREAM_START * 8
        self.end = len(data) * 8

    def read_bit(self):
        if self.pos >= self.end:
            raise ValueError(f"unexpected end of input at bit {self.pos}")
        pos = self.pos
        self.pos += 1
        return (self.data[pos // 8] >> (7 - pos % 8)) & 1

    def read(self, width):
        """Read an unsigned MSB-first field, including unaligned raw blocks."""
        first = self.pos // 8
        end = self.pos + width
        if end > self.end:
            raise ValueError(f"truncated {width}-bit field at bit {self.pos}")
        self.pos = end
        word = int.from_bytes(self.data[first:(end + 7) // 8], "big")
        return (word >> (-end % 8)) & ((1 << width) - 1)

    def grouped_value(self, first_width, growth, allow_padding=False):
        # Each zero in the prefix skips a complete group of values and
        # increases the width of the payload in the next group.
        width = first_width
        while self.pos < self.end:
            if self.read_bit():
                payload = self.read(width)
                skipped = ((1 << width) - (1 << first_width)) // ((1 << growth) - 1)
                return skipped + payload
            width += growth
        if allow_padding:
            return None
        raise ValueError("missing distance field at end of input")


def read_token(reader, out):
    """Append one token to out. Return False upon consuming the zero trailer."""
    start = reader.pos
    if reader.read_bit():
        out.append(reader.read(8))
        return True

    length_code = reader.grouped_value(2, 1, allow_padding=True)
    if length_code is None:
        return False
    length = 3 + length_code
    gap = reader.grouped_value(4, 2)
    if gap == 15:
        out.extend(reader.read(length * 8).to_bytes(length, "big"))
    else:
        # The gap is measured back to the END of the source interval.
        source = len(out) - gap - length
        if source < 0:
            raise ValueError(f"copy before start of image at input bit {start}")
        out.extend(out[source:source + length])
    return True


def validate_load_records(image):
    pos = 0
    while pos + 8 <= len(image):
        size, _address = struct.unpack_from(">II", image, pos)
        pos += 8
        if size == 0:
            if pos != len(image):
                raise ValueError("extra data after final load record")
            return
        if size > len(image) - pos:
            raise ValueError(f"incomplete load record at output offset {pos - 8:#x}")
        pos += size
    raise ValueError("missing final load record")


def decode_ldp(data):
    if len(data) < STREAM_START:
        raise ValueError("truncated LDP header")
    size, expected_crc = struct.unpack_from(">II", data, 0x0C)
    if size != len(data):
        raise ValueError(f"header size {size} differs from file size {len(data)}")
    actual_crc = container_crc(data)
    if actual_crc != expected_crc:
        raise ValueError(f"container CRC {actual_crc:08X} differs from header {expected_crc:08X}")

    reader = BitReader(data)
    image = bytearray()
    while reader.pos < reader.end:
        if not read_token(reader, image):
            break
    validate_load_records(image)
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?", default=Path("gmsx_main.ldp"))
    parser.add_argument("output", type=Path, nargs="?", default=Path("decompressed.bin"))
    args = parser.parse_args()
    try:
        if args.output.exists() and args.output.samefile(args.input):
            raise ValueError("input and output must be different files")
        image = decode_ldp(args.input.read_bytes())
        args.output.write_bytes(image)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    print(f"{args.output}  {len(image):,} bytes  SHA-256 {hashlib.sha256(image).hexdigest()}")


if __name__ == "__main__":
    main()
