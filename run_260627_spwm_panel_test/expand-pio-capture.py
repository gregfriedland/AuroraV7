#!/usr/bin/env python3
"""Expand RP1 SPWM repeat commands into the original flat command stream."""

import argparse
import hashlib
import struct
from pathlib import Path


class PioCaptureExpander:
    PIN_MASK = (1 << 28) - 1
    PULSE_FLAG = 1 << 28
    REPEAT_SHIFT = 29
    REPEAT_MASK = 7 << REPEAT_SHIFT
    def expand(self, source: Path, destination: Path) -> tuple[int, int, str]:
        encoded = source.read_bytes()
        if not encoded or len(encoded) % 4:
            raise ValueError("capture must contain complete 32-bit commands")

        expanded = bytearray()
        pulse_count = 0
        for (command,) in struct.iter_unpack("<I", encoded):
            state = command & self.PIN_MASK
            repeats = (command & self.REPEAT_MASK) >> self.REPEAT_SHIFT
            if command & self.PULSE_FLAG:
                count = repeats + 1
                expanded.extend(struct.pack("<I", state | self.PULSE_FLAG) * count)
                pulse_count += count
            else:
                if repeats:
                    raise ValueError("non-pulse command has a repeat count")
                expanded.extend(struct.pack("<I", state))

        destination.write_bytes(expanded)
        return len(expanded) // 4, pulse_count, hashlib.sha256(expanded).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()

    words, pulses, digest = PioCaptureExpander().expand(args.source, args.destination)
    print(f"expanded_words={words} pulses={pulses} sha256={digest}")
    if args.compare is not None:
        reference_digest = hashlib.sha256(args.compare.read_bytes()).hexdigest()
        if digest != reference_digest:
            raise SystemExit(f"capture mismatch: reference_sha256={reference_digest}")
        print(f"matches={args.compare}")
