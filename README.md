# WFDB label repair

Rename the first of two identically labeled channels in a local WFDB recording. You choose its new name from what you know about the recording. The tool writes a separate `.wfdb` archive that Python WFDB can open and save, and preserves every header byte outside the edited name.

| Example | First channel | Second channel | Digital samples |
|---|---|---|---|
| [Original header](demo/demo.hea) | Signal | Signal | 8 frames × 2 |
| Reopened archive | Bench input A | Signal | All 16 values checked |

## Try the eight-frame recording

Start in the [extracted release](https://github.com/Bender1011001/wfdb-label-repair/releases/tag/v0.1.0) or repository root with Python 3.11 or 3.12. The dependency file pins WFDB 5.5.1. Use an output filesystem that supports hard links.

**Windows PowerShell**

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe repair_duplicate_labels.py demo --output out --first-name "Bench input A" --verify-samples
.\.venv\Scripts\python.exe -c "import wfdb; r = wfdb.rdrecord('out/demo.wfdb', physical=False); print(r.sig_name, r.d_signal.shape)"
~~~

**Linux or macOS**

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python repair_duplicate_labels.py demo --output out --first-name "Bench input A" --verify-samples
.venv/bin/python -c "import wfdb; r = wfdb.rdrecord('out/demo.wfdb', physical=False); print(r.sig_name, r.d_signal.shape)"
~~~

The first repair prints a JSON receipt with `"status": "created"` and `"full_sample_values_compared": 16`. The readback prints `['Bench input A', 'Signal'] (8, 2)`. Repeat the repair command and the tool verifies the existing archive and reports `reused`.

Both demo channels contain invented integer sequences. The first is `0, 2, 5, 4, 1, -2, -4, 0` and the second is `1, 1, 2, 3, 5, 3, 2, 1`. The 32-byte `demo/demo.dat` file interleaves them as little-endian signed 16-bit samples.

## Repair your own recordings

Pass one or more `.hea` paths or a directory tree in place of `demo`. Put the output directory outside the input tree. Directory input preserves the relative subdirectories. Each record produces one JSON line with its status. A failed repair sets a nonzero exit code. On the current branch, an invalid input plan produces a single failure with `"stage": "inputs"` before any records are written. This covers missing paths, nested outputs and conflicting archive names.

Version 0.1.0 supports local, single-segment, two-channel records with explicit signal names and flat local waveform filenames. The replacement must be nonempty printable ASCII with no surrounding whitespace. Records with distinct labels are skipped.

The archive includes each referenced waveform file and same-record `recordname.*` sidecar beside the header, excluding existing `.wfdb` archives. The tool reopens the result, compares header fields, exercises the WFDB header writer, and checks SHA-256 hashes of the archived members. `--verify-samples` also compares every digital value against the source in chunks and requires one sample per channel per frame. The tool publishes an archive after verification and preserves a conflicting existing destination.

## Run the tests

Run the regression suite from the same environment.

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

~~~sh
.venv/bin/python -m unittest discover -s tests -v
~~~

The suite checks the supplied sample values, sidecar and header bytes, repeated runs, conflicts, distinct labels and missing waveforms. During development the same runtime modules also compared all 19,322,880 digital values of Long Term AF Database record 00 on Windows and Linux. The bundled example and regression suite run with generated data. [Long Term AF Database](https://physionet.org/content/ltafdb/1.0.0/) · [WFDB Python I/O](https://wfdb.readthedocs.io/en/latest/io.html)

Released under the [MIT license](LICENSE).
