import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import wfdb


ROOT = Path(__file__).resolve().parents[1]
FRAMES = [[0, 1], [2, 1], [5, 2], [4, 3], [1, 5], [-2, 3], [-4, 2], [0, 1]]


class RepairTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.source = self.work / "demo"
        self.out = self.work / "out"
        shutil.copytree(ROOT / "demo", self.source)

    def run_repair(self, new_name="Bench input A"):
        command = [sys.executable, "-B", str(ROOT / "repair_duplicate_labels.py"), str(self.source),
                   "--output", str(self.out), "--first-name", new_name, "--verify-samples"]
        completed = subprocess.run(command, cwd=self.work, capture_output=True, text=True, timeout=90)
        self.assertTrue(completed.stdout.strip(), completed.stderr)
        return completed.returncode, json.loads(completed.stdout)

    def test_repair_readback_and_reuse(self):
        (self.source / "demo.notes.txt").write_bytes(b"Invented test record.\n")
        original = {path.name: path.read_bytes() for path in self.source.iterdir()}
        expected = dict(original)
        expected["demo.hea"] = original["demo.hea"].replace(b"Signal", b"Bench input A", 1)
        hashes = {name: hashlib.sha256(content).hexdigest() for name, content in expected.items()}

        target = self.out / "demo.wfdb"
        for status in ("created", "reused"):
            code, receipt = self.run_repair()
            self.assertEqual(code, 0, receipt)
            self.assertEqual(receipt["status"], status)
            self.assertEqual(receipt["full_sample_values_compared"], 16)
            self.assertEqual(receipt["members_sha256"], hashes)
            with ZipFile(target) as archive:
                self.assertEqual({name: archive.read(name) for name in archive.namelist()}, expected)

        decoded = wfdb.rdrecord(str(target), physical=False)
        self.assertEqual(decoded.sig_name, ["Bench input A", "Signal"])
        self.assertEqual(decoded.d_signal.tolist(), FRAMES)
        self.assertEqual({path.name: path.read_bytes() for path in self.source.iterdir()}, original)

    def test_conflicting_destination(self):
        code, receipt = self.run_repair()
        self.assertEqual(code, 0, receipt)
        target = self.out / "demo.wfdb"
        first = target.read_bytes()
        code, receipt = self.run_repair("Another label")
        self.assertNotEqual(code, 0)
        self.assertEqual(receipt["status"], "failed")
        self.assertEqual(target.read_bytes(), first)

    def test_distinct_names(self):
        header = self.source / "demo.hea"
        header.write_bytes(header.read_bytes().replace(b"Signal", b"Distinct", 1))
        code, receipt = self.run_repair()
        self.assertEqual(code, 0, receipt)
        self.assertEqual(receipt["status"], "skipped")
        self.assertFalse((self.out / "demo.wfdb").exists())

    def test_invalid_input_plan_reports_json_before_writing(self):
        other = self.work / "another"
        shutil.copytree(self.source, other)
        cases = [
            ([self.source], self.source / "nested", "outside the input tree"),
            ([self.source, self.work / "absent.hea"], self.out, "absent.hea"),
            ([self.source / "demo.hea", other / "demo.hea"], self.out, "share an output path"),
        ]
        for sources, output, reason in cases:
            with self.subTest(reason=reason):
                command = [sys.executable, "-B", str(ROOT / "repair_duplicate_labels.py"),
                           *map(str, sources), "--output", str(output), "--first-name", "Input A"]
                result = subprocess.run(command, cwd=self.work, capture_output=True, text=True, timeout=90)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("Traceback", result.stderr)
                receipt = json.loads(result.stdout)
                self.assertEqual(receipt["status"], "failed")
                self.assertEqual(receipt["stage"], "inputs")
                self.assertIn(reason, receipt["reason"])
                self.assertFalse(output.exists())

    def test_missing_waveform(self):
        (self.source / "demo.dat").unlink()
        code, receipt = self.run_repair()
        self.assertNotEqual(code, 0)
        self.assertEqual(receipt["status"], "failed")
        self.assertFalse((self.out / "demo.wfdb").exists())


if __name__ == "__main__":
    unittest.main()
