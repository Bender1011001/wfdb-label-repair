"""Rename one named channel of an ordinary WFDB header using the public header grammar."""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


@dataclass(frozen=True)
class SignalRow:
    start: int
    filename: bytes
    format: bytes
    name_start: int
    name_end: int


def signal_rows(header):
    lines = []
    offset = 0
    for line in header.splitlines(keepends=True):
        body = line.rstrip(b"\r\n")
        if body.strip() and not body.lstrip().startswith(b"#"):
            lines.append((offset, body))
        offset += len(line)
    if not lines:
        raise ValueError("Empty header")
    record = lines[0][1].split()
    if len(record) < 2 or b"/" in record[0]:
        raise ValueError("Expected one ordinary single-segment WFDB record")
    count = int(record[1])
    if len(lines) <= count or count <= 0:
        raise ValueError("Missing signal definitions")
    rows = []
    for start, line in lines[1:1 + count]:
        tokens = list(re.finditer(rb"[^ \t]+", line))
        if len(tokens) < 9:
            raise ValueError("Expected explicit named signal definitions")
        rows.append(SignalRow(start, tokens[0].group(), tokens[1].group(), start + tokens[8].start(),
                              start + len(line.rstrip(b" \t"))))
    return rows


def rename_header(header, channel, expected, new):
    rows = signal_rows(header)
    if not 0 <= channel < len(rows):
        raise ValueError("Channel index is outside the recording")
    old, replacement = expected.encode("ascii"), new.encode("ascii")
    if not replacement or replacement != replacement.strip() or any(c < 32 or c > 126 for c in replacement):
        raise ValueError("Use a nonempty printable ASCII label with no surrounding whitespace")
    row = rows[channel]
    if header[row.name_start:row.name_end] != old:
        raise ValueError("Existing signal description does not match the expected value")
    return header[:row.name_start] + replacement + header[row.name_end:]


def write_new(path, data):
    # Publish a completed copy without overwriting an existing user file.
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(data)
        os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--expected", required=True)
    parser.add_argument("--new-name", required=True)
    args = parser.parse_args()
    write_new(args.destination, rename_header(args.source.read_bytes(), args.channel, args.expected, args.new_name))
