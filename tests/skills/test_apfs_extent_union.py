"""Tests for the disk-cleanup macOS APFS extent-union helper."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "home/dot_agents/skills/disk-cleanup/scripts/apfs-extent-union.c"


class ApfsExtentUnionSource(unittest.TestCase):
    def test_source_safety_invariants(self):
        text = SOURCE.read_text(encoding="utf-8")
        self.assertIn("F_LOG2PHYS_EXT", text)
        self.assertIn("SEEK_DATA", text)
        self.assertIn("SEEK_HOLE", text)
        self.assertIn("SF_DATALESS", text)
        self.assertIn("UF_COMPRESSED", text)
        self.assertIn("O_RDONLY | O_NONBLOCK", text)
        self.assertIn("__builtin_add_overflow", text)
        self.assertNotIn("alloc[256]", text)


@unittest.skipUnless(sys.platform == "darwin", "F_LOG2PHYS_EXT APFS helper builds and runs on macOS only")
class ApfsExtentUnionCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.build_dir.cleanup)
        cls.binary = Path(cls.build_dir.name) / "apfs-extent-union"
        result = subprocess.run(
            ["cc", "-O2", "-Wall", "-Wextra", "-Werror", str(SOURCE), "-o", str(cls.binary)],
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"cc failed:\n{result.stderr}\n{result.stdout}")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def _run(self, *paths, expect_rc: int = 0):
        res = subprocess.run([str(self.binary), *(str(p) for p in paths)], text=True, capture_output=True)
        self.assertEqual(res.returncode, expect_rc, res.stderr + "\n" + res.stdout)
        match = re.search(r"UNION=[0-9.]+ GiB \((\d+) bytes\)", res.stdout)
        self.assertIsNotNone(match, res.stdout)
        return int(match.group(1)), res.stdout

    def test_usage_error_without_args(self):
        res = subprocess.run([str(self.binary)], text=True, capture_output=True)
        self.assertEqual(res.returncode, 2)
        self.assertIn("usage:", res.stderr)

    def test_empty_directory(self):
        empty = self.root / "empty"
        empty.mkdir()
        union_bytes, stdout = self._run(empty)
        self.assertEqual(union_bytes, 0)
        self.assertIn("files=0 extents=0", stdout)
        self.assertNotIn("[INCOMPLETE]", stdout)

    def test_missing_input_exits_nonzero_and_marks_incomplete(self):
        missing = self.root / "does-not-exist"
        union_bytes, stdout = self._run(missing, expect_rc=1)
        self.assertEqual(union_bytes, 0)
        self.assertIn("errors=1", stdout)
        self.assertIn("[INCOMPLETE]", stdout)

    def test_sparse_file_with_leading_hole_counts_allocated_data(self):
        sparse = self.root / "sparse.bin"
        with sparse.open("wb") as handle:
            handle.seek(16 * 1024 * 1024)
            handle.write(b"\xab" * 8192)
            handle.flush()
            os.fsync(handle.fileno())
        union_bytes, stdout = self._run(sparse)
        # SEEK_DATA must skip the 16 MiB leading hole and measure the real allocated blocks.
        self.assertGreaterEqual(union_bytes, 8192)
        self.assertLess(union_bytes, 16 * 1024 * 1024)
        self.assertIn("errors=0", stdout)

    def test_deduplicates_apfs_clones_edited_clones_and_hard_links(self):
        size = 2 * 1024 * 1024  # 2 MiB
        d1 = self.root / "d1"
        d2 = self.root / "d2"
        d1.mkdir()
        d2.mkdir()
        src = d1 / "blob.bin"
        src.write_bytes(os.urandom(size))

        # Baseline single file.
        single_union, _ = self._run(d1)
        self.assertGreaterEqual(single_union, size)

        # Untouched APFS clone: extent union stays equal to a single copy.
        clone = d2 / "blob-clone.bin"
        cp = subprocess.run(["cp", "-c", str(src), str(clone)], text=True, capture_output=True)
        if cp.returncode != 0:
            self.skipTest(f"APFS cp -c not supported on temp filesystem: {cp.stderr.strip()}")
        clone_union, _ = self._run(d1, d2)
        self.assertEqual(clone_union, single_union)

        # Partially edited clone (4 KiB overwritten at start): shares nearly all extents.
        with clone.open("r+b") as handle:
            handle.seek(0)
            handle.write(b"\x5a" * 4096)
        edited_union, _ = self._run(d1, d2)
        # Should grow by roughly one 4 KiB block (far below 2x = 4 MiB).
        self.assertGreaterEqual(edited_union, single_union)
        self.assertLess(edited_union, single_union + 128 * 1024)

        # Hard link adds zero extra extents.
        hlink = d2 / "blob-hardlink.bin"
        os.link(src, hlink)
        hlink_union, _ = self._run(d1, d2)
        self.assertEqual(hlink_union, edited_union)


if __name__ == "__main__":
    unittest.main()
