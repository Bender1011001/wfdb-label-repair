"""Make independent, reopenable WFDB archives from recordings with two identical channel labels."""

import argparse
from copy import deepcopy
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

import numpy as np
import wfdb
from wfdb.io.archive import WFDBArchive

from ordinary_edit import rename_header


METADATA = ("record_name", "n_sig", "fs", "counter_freq", "base_counter", "sig_len", "base_time",
            "base_date", "file_name", "fmt", "samps_per_frame", "skew", "byte_offset", "adc_gain", "baseline",
            "units", "adc_res", "adc_zero", "init_value", "checksum", "block_size", "sig_name", "comments")


def hash_source(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def collect_members(header, record):
    members = {p.name: p for p in header.parent.glob(header.stem + ".*")
               if p.is_file() and p != header and p.suffix.lower() != ".wfdb"}
    for name in record.file_name:
        if not name or not re.fullmatch(r"[-\w]+(?:\.[-\w]+)*", name, flags=re.ASCII):
            raise ValueError(f"The signal file must be a flat local WFDB filename: {name!r}")
        path = header.parent / name
        if not path.is_file():
            raise FileNotFoundError(f"Missing signal file {path}")
        members[name] = path
    return members


def validate_archive(archive_path, source_header, source_record, new_name, hashes, full_read):
    observed = wfdb.rdheader(str(archive_path))
    expected = deepcopy(source_record)
    expected.sig_name[0] = new_name
    for field in METADATA:
        if getattr(observed, field) != getattr(expected, field):
            raise ValueError(f"Reopened archive changed {field}")
    with TemporaryDirectory(prefix="wfdb-writer-check-") as ordinary:
        observed.wrheader(write_dir=ordinary)
        saved = wfdb.rdheader(str(Path(ordinary) / observed.record_name))
        if saved.sig_name != expected.sig_name:
            raise ValueError("Ordinary writer changed a channel name")
    with WFDBArchive(str(archive_path)) as archive:
        names = archive.namelist()
        if len(names) != len(hashes) or set(names) != hashes.keys():
            raise ValueError("Archive members differ from the supplied recording")
        for name, reference in hashes.items():
            with archive.open(name) as f:
                if file_digest(f, "sha256").hexdigest() != reference:
                    raise ValueError(f"Archived bytes differ at {name}")
    if not full_read:
        return 0
    if any(v != 1 for v in (source_record.samps_per_frame or [])):
        raise ValueError("Complete validation currently supports one sample per channel per frame")
    source = str(source_header.with_suffix(""))
    count = source_record.sig_len
    for start in range(0, count, 250_000):
        end = min(start + 250_000, count)
        options = dict(sampfrom=start, sampto=end, physical=False, return_res=32, ignore_skew=True)
        before = wfdb.rdrecord(source, **options).d_signal
        after = wfdb.rdrecord(str(archive_path), **options).d_signal
        if before.shape != (end - start, 2) or not np.array_equal(before, after):
            raise ValueError(f"Digital samples differ in frames {start} to {end - 1}")
    return count * 2


def repair(header, destination, new_name, verify_samples=False):
    header, destination = Path(header).resolve(), Path(destination).resolve()
    if header.suffix.lower() != ".hea":
        raise ValueError(f"Expected a WFDB header: {header}")
    raw = header.read_bytes()
    record = wfdb.rdheader(str(header.with_suffix("")))
    result = {"source": str(header), "source_header_sha256": sha256(raw).hexdigest()}
    if record.n_sig != 2:
        return {**result, "status": "skipped", "reason": f"{record.n_sig} channels"}
    if not isinstance(record, wfdb.Record):
        raise ValueError("This directory workflow requires a single-segment record")
    if record.sig_name[0] != record.sig_name[1]:
        return {**result, "status": "skipped", "reason": "labels already unique", "names": list(record.sig_name)}
    old = record.sig_name[0]
    if new_name == old:
        raise ValueError("The replacement must differ from the common channel label")
    if header.name != record.record_name + ".hea":
        raise ValueError("The source header filename and internal record name must agree")
    edited = rename_header(raw, 0, old, new_name)
    members = collect_members(header, record)
    hashes = {name: hash_source(path) for name, path in sorted(members.items())}
    hashes[header.name] = sha256(edited).hexdigest()
    target = destination / (record.record_name + ".wfdb")
    destination.mkdir(parents=True, exist_ok=True)
    if target.exists():
        validated = validate_archive(target, header, record, new_name, hashes, verify_samples)
        state = "reused"
    else:
        with TemporaryDirectory(prefix=".wfdb-relabel-", dir=destination) as temporary:
            pending = Path(temporary) / target.name
            with WFDBArchive(str(pending), mode="w") as archive:
                archive.write(header.name, edited)
                for _, path in sorted(members.items()):
                    archive.add_file(str(path))
            validated = validate_archive(pending, header, record, new_name, hashes, verify_samples)
            if header.read_bytes() != raw:
                raise ValueError("Source header changed while packing")
            try:
                # Atomic, exclusive publication. The link is to our completely independent finished archive.
                os.link(pending, target)
                state = "created"
            except FileExistsError:
                validated = validate_archive(target, header, record, new_name, hashes, verify_samples)
                state = "reused"
    return {**result, "status": state, "archive": str(target), "names": [new_name, old],
            "members_sha256": hashes, "full_sample_values_compared": validated}


def inputs(sources, output):
    found = {}
    for item in sources:
        item = item.resolve()
        if item.is_dir():
            if output == item or output.is_relative_to(item):
                raise ValueError(f"Place --output {output} outside the input tree {item}")
            records = sorted(item.rglob("*.hea"))
            if not records:
                raise ValueError(f"No .hea headers under {item}")
            for path in records:
                found.setdefault(path, output / path.parent.relative_to(item))
        elif item.is_file():
            found.setdefault(item, output)
        else:
            raise FileNotFoundError(f"No file or directory at {item}. Pass a local .hea header or directory.")
    planned = {}
    for path, folder in found.items():
        target = folder / path.with_suffix(".wfdb").name
        if target in planned:
            raise ValueError(f"Two input records would share an output path: {planned[target]} and {path}")
        planned[target] = path
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="+", type=Path, help="local .hea files or a directory tree")
    parser.add_argument("--output", type=Path, required=True, help="directory for completed .wfdb archives")
    parser.add_argument("--first-name", required=True, help="replacement name for the first channel")
    parser.add_argument("--verify-samples", action="store_true", help="decode and compare both complete digital signals")
    args = parser.parse_args()
    failures = 0
    try:
        plan = inputs(args.source, args.output.resolve())
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "failed", "stage": "inputs", "reason": str(exc)}))
        return 1
    for header, dest in plan.items():
        try:
            result = repair(header, dest, args.first_name, args.verify_samples)
        except (OSError, ValueError, TypeError) as exc:
            result = {"source": str(header), "status": "failed", "reason": str(exc)}
            failures += 1
        print(json.dumps(result), flush=True)
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
