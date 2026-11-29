"""Unit tests for the macOS mbx-build-volume helper (check, setup, migrate-targets)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "home/dot_local/bin/executable_mbx-build-volume"


def load_module():
    loader = importlib.machinery.SourceFileLoader("mbx_build_volume", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


MOD = load_module()
GIB = 1024 ** 3


def plist_bytes(obj) -> bytes:
    return plistlib.dumps(obj)


class SizeAndTomlParsing(unittest.TestCase):
    def test_parse_size_bytes_matches_mbx_units(self):
        self.assertEqual(MOD.parse_size_bytes("40GiB"), 40 * GIB)
        self.assertEqual(MOD.parse_size_bytes("40 GiB"), 40 * GIB)
        self.assertEqual(MOD.parse_size_bytes("40.5GiB"), int(40.5 * GIB))
        self.assertEqual(MOD.parse_size_bytes("40G"), 40_000_000_000)
        self.assertEqual(MOD.parse_size_bytes("40GB"), 40_000_000_000)
        self.assertEqual(MOD.parse_size_bytes("512MiB"), 512 * 1024 ** 2)
        self.assertEqual(MOD.parse_size_bytes("40000000000"), 40_000_000_000)
        self.assertEqual(MOD.parse_size_bytes("0"), 0)
        self.assertIsNone(MOD.parse_min_free_size("none"))
        self.assertIsNone(MOD.parse_min_free_size("NONE"))
        self.assertIsNone(MOD.parse_min_free_size("0GiB"))
        self.assertEqual(MOD.parse_min_free_size("5GiB"), 5 * GIB)
        for bad in ("", "0.5", "40gig", "-5GiB", "GiB", "abc", "18446744073709551616"):
            with self.subTest(raw=bad):
                with self.assertRaises(ValueError):
                    MOD.parse_size_bytes(bad)

    def test_fallback_toml_parser_handles_header_comments_and_unicode(self):
        text = """
[data]
    profile = "standalone"

[data.mbx]  # inline comment on table header
    "cacheDir" = "/Volumes/Caf\u00e9Cache/mbx"  # inline comment
    'maxTotalSize' = '40GiB'
    minFreeSize = "none"

[data.modules]
    tools = true
"""
        parsed = MOD._parse_toml_section_fallback(text, "data.mbx")
        self.assertEqual(
            parsed,
            {"cacheDir": "/Volumes/CaféCache/mbx", "maxTotalSize": "40GiB", "minFreeSize": "none"},
        )
        for bad_toml in (
            "[data]\nmbx = false\n",
            '[data]\nmbx = { cacheDir = "/Volumes/Test/mbx" }\n',
        ):
            with self.subTest(bad_toml=bad_toml):
                with self.assertRaises(ValueError):
                    MOD._parse_toml_section_fallback(bad_toml, "data.mbx")

    def test_malformed_chezmoi_config_surfaces_error(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "chezmoi.toml"
            bad.write_text("[data.mbx]\ncacheDir = [not-valid\n", encoding="utf-8")
            vals, err = MOD.load_chezmoi_mbx_config(bad)
            self.assertEqual(vals, {})
            self.assertIsNotNone(err)
            self.assertIn("could not parse", err)

            bad_utf8 = Path(td) / "bad-utf8.toml"
            bad_utf8.write_bytes(b"\xff\xfe[data.mbx]\n")
            vals2, err2 = MOD.load_chezmoi_mbx_config(bad_utf8)
            self.assertEqual(vals2, {})
            self.assertIsNotNone(err2)
            self.assertIn("could not read", err2)


class CheckBuildVolumeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.volumes = self.base / "Volumes"
        self.volumes.mkdir()
        self.vol = self.volumes / "TestBuildVol"
        self.vol.mkdir()
        self.chezmoi_cfg = self.base / "chezmoi.toml"
        self.chezmoi_cfg.write_text(
            '[data.mbx]\n'
            f'cacheDir = "{self.vol}/mbx"\n'
            'maxTotalSize = "40GiB"\n',
            encoding="utf-8",
        )

    def _run_check(
        self,
        *,
        vol_exists: bool = True,
        same_dev: bool = False,
        fs_type: str = "apfs",
        excluded_out: str | None = None,
        snapshots: list[dict] | None = None,
        quota: int = 60 * GIB,
        avail: int = 50 * GIB,
        mbx_values: dict[str, str] | None = None,
        extra_env: dict[str, str] | None = None,
        cli_args: list[str] | None = None,
        use_json: bool = True,
    ):
        if not vol_exists and self.vol.exists():
            self.vol.rmdir()
        mount_str = str(self.vol)
        if excluded_out is None:
            excluded_out = f"[Excluded]  {mount_str}\n"
        if snapshots is None:
            snapshots = []
        if mbx_values is None:
            mbx_values = {
                "cache_dir": f"{mount_str}/mbx",
                "gc.max_total_size": "40GiB",
                "gc.min_free_size": "",
                "target.root": "",
            }

        def fake_run_cmd(cmd, *, check=False):
            if cmd[:3] == ["diskutil", "info", "-plist"]:
                payload = {
                    "MountPoint": mount_str,
                    "FilesystemType": fs_type,
                    "DeviceIdentifier": "disk9s2",
                    "APFSContainerReference": "disk9",
                    "VolumeName": "TestBuildVol",
                }
                return subprocess.CompletedProcess(cmd, 0, plist_bytes(payload), b"")
            if cmd[:4] == ["diskutil", "apfs", "list", "-plist"]:
                payload = {
                    "Containers": [
                        {
                            "ContainerReference": "disk9",
                            "Volumes": [
                                {
                                    "DeviceIdentifier": "disk9s2",
                                    "Name": "TestBuildVol",
                                    "CapacityQuota": quota,
                                    "CapacityInUse": 2 * GIB,
                                }
                            ],
                        }
                    ]
                }
                return subprocess.CompletedProcess(cmd, 0, plist_bytes(payload), b"")
            if cmd[:4] == ["diskutil", "apfs", "listSnapshots", "-plist"]:
                return subprocess.CompletedProcess(cmd, 0, plist_bytes({"Snapshots": snapshots}), b"")
            if cmd[:2] == ["tmutil", "isexcluded"]:
                return subprocess.CompletedProcess(cmd, 0, excluded_out.encode("utf-8"), b"")
            raise AssertionError(f"unexpected command: {cmd}")

        real_stat = os.stat

        def fake_stat(path, *a, **kw):
            st = real_stat(path, *a, **kw)
            norm = os.path.normpath(str(path))
            if norm == os.path.normpath(str(self.volumes)):
                return types.SimpleNamespace(st_dev=100, st_mode=st.st_mode)
            if norm == os.path.normpath(mount_str) or norm.startswith(os.path.normpath(mount_str) + os.sep):
                return types.SimpleNamespace(st_dev=100 if same_dev else 200, st_mode=st.st_mode)
            return st

        def fake_statvfs(_path):
            return types.SimpleNamespace(f_frsize=4096, f_bavail=avail // 4096)

        def fake_query_mbx(_bin, key):
            return mbx_values.get(key, ""), ""

        env = {"MBX_VOLUMES_ROOT": str(self.volumes)}
        if extra_env:
            env.update(extra_env)

        argv = ["check", "--chezmoi-config", str(self.chezmoi_cfg)]
        if use_json:
            argv.append("--json")
        argv.extend(cli_args or [])
        buf_out = io.StringIO()
        buf_err = io.StringIO()
        with (
            mock.patch.dict(os.environ, env, clear=False),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(MOD, "find_mbx_binary", return_value="/fake/mbx"),
            mock.patch.object(MOD, "query_mbx_setting", side_effect=fake_query_mbx),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch.object(os, "statvfs", side_effect=fake_statvfs),
            mock.patch("sys.stdout", buf_out),
            mock.patch("sys.stderr", buf_err),
        ):
            for k in ("MBX_CACHE_DIR", "MBX_GC_MAX_TOTAL_SIZE"):
                if not extra_env or k not in extra_env:
                    os.environ.pop(k, None)
            rc = MOD.main(argv)
        data = json.loads(buf_out.getvalue()) if use_json and buf_out.getvalue().strip() else None
        return rc, data, buf_out.getvalue(), buf_err.getvalue()

    def test_healthy_volume_passes_all_checks(self):
        rc, data, _, _ = self._run_check()
        self.assertEqual(rc, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["failures"], 0)
        self.assertEqual(data["warnings"], 0)
        self.assertEqual(
            {c["name"]: c["status"] for c in data["checks"]},
            {
                "volume_mounted": "pass",
                "tm_excluded": "pass",
                "no_tm_snapshots": "pass",
                "mbx_cache_dir": "pass",
                "mbx_budget": "pass",
                "budget_below_quota": "pass",
            },
        )
        # --quiet-ok prints nothing when clean.
        rc_q, _, out_q, err_q = self._run_check(use_json=False, cli_args=["--quiet-ok"])
        self.assertEqual(rc_q, 0)
        self.assertEqual(out_q, "")
        self.assertEqual(err_q, "")

    def test_unmounted_volume_reports_mount_remediation(self):
        rc, data, _, _ = self._run_check(vol_exists=False)
        self.assertEqual(rc, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["volume_mounted"]["status"], "fail")
        self.assertIn("diskutil mount disk9s2", by_name["volume_mounted"]["remediation"])

    def test_shadow_directory_on_parent_fs_fails(self):
        rc, data, _, _ = self._run_check(same_dev=True)
        self.assertEqual(rc, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["volume_mounted"]["status"], "fail")
        self.assertIn("plain directory on the parent filesystem", by_name["volume_mounted"]["detail"])

    def test_missing_tm_exclusion_fails(self):
        rc, data, _, _ = self._run_check(excluded_out=f"[Included]  {self.vol}\n")
        self.assertEqual(rc, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["tm_excluded"]["status"], "fail")
        self.assertIn("sudo tmutil addexclusion -v", by_name["tm_excluded"]["remediation"])

    def test_tm_snapshots_present_fails_with_delete_hint(self):
        snaps = [
            {"SnapshotName": "com.apple.TimeMachine.2026-11-28-080000.local", "SnapshotUUID": "UUID-1"},
            {"SnapshotName": "com.apple.TimeMachine.2026-11-29-080000.local", "SnapshotUUID": "UUID-2"},
        ]
        rc, data, _, _ = self._run_check(snapshots=snaps)
        self.assertEqual(rc, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["no_tm_snapshots"]["status"], "fail")
        self.assertIn("2 Time Machine snapshot(s)", by_name["no_tm_snapshots"]["detail"])
        self.assertIn("deleteSnapshot disk9s2 -uuid UUID-1 -wait", by_name["no_tm_snapshots"]["remediation"])

    def test_quota_floor_none_and_quiet_ok_warning_visibility(self):
        # Missing hard quota fails.
        rc, data, _, _ = self._run_check(quota=0)
        self.assertEqual(rc, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["budget_below_quota"]["status"], "fail")

        # Budget >= quota fails.
        rc, data, _, _ = self._run_check(quota=40 * GIB)
        self.assertEqual(rc, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["budget_below_quota"]["status"], "fail")

        # Budget < quota, but budget + default min_free_size (5 GiB floor) >= 42 GiB -> WARN.
        rc, data, _, _ = self._run_check(quota=42 * GIB)
        self.assertEqual(rc, 0)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["budget_below_quota"]["status"], "warn")

        # --quiet-ok MUST print warning-only drift to stderr (never swallow actionable warnings during bootstrap).
        rc_q, _, out_q, err_q = self._run_check(quota=42 * GIB, use_json=False, cli_args=["--quiet-ok"])
        self.assertEqual(rc_q, 0)
        self.assertEqual(out_q, "")
        self.assertIn("[WARN] budget_below_quota", err_q)

        # Strict mode fails on warning.
        rc_strict, _, _, _ = self._run_check(quota=42 * GIB, cli_args=["--strict"])
        self.assertEqual(rc_strict, 1)

        # gc.min_free_size = "none" disables the floor -> no false capacity warning even at 42 GiB quota or low avail!
        rc_none, data_none, _, _ = self._run_check(
            quota=42 * GIB,
            avail=1 * GIB,
            mbx_values={
                "cache_dir": f"{self.vol}/mbx",
                "gc.max_total_size": "40GiB",
                "gc.min_free_size": "none",
                "target.root": "",
            },
        )
        self.assertEqual(rc_none, 0)
        self.assertEqual(data_none["warnings"], 0)
        by_name = {c["name"]: c for c in data_none["checks"]}
        self.assertIn("min_free_size disabled", by_name["budget_below_quota"]["detail"])

        # Low available space below default min_free_size warns.
        rc, data, _, _ = self._run_check(quota=60 * GIB, avail=2 * GIB)
        self.assertEqual(rc, 0)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["budget_below_quota"]["status"], "warn")
        self.assertIn("prune the cache to empty", by_name["budget_below_quota"]["detail"])

    def test_mbx_drift_and_env_shadowing(self):
        # Relative target.root = "targets" resolves under cache_dir on the build volume -> PASS!
        rc_rel, data_rel, _, _ = self._run_check(
            mbx_values={
                "cache_dir": f"{self.vol}/mbx",
                "gc.max_total_size": "40GiB",
                "gc.min_free_size": "",
                "target.root": "targets",
            }
        )
        self.assertEqual(rc_rel, 0)
        self.assertEqual({c["name"]: c["status"] for c in data_rel["checks"]}["mbx_cache_dir"], "pass")

        rc, data, _, _ = self._run_check(
            mbx_values={
                "cache_dir": f"{self.vol}/mbx",
                "gc.max_total_size": "40GiB",
                "gc.min_free_size": "",
                "target.root": "/Users/example/Library/Caches/mbx/targets",
            }
        )
        self.assertEqual(rc, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["mbx_cache_dir"]["status"], "fail")
        self.assertIn("target.root", by_name["mbx_cache_dir"]["detail"])

        rc, data, _, _ = self._run_check(
            mbx_values={
                "cache_dir": f"{self.vol}/mbx",
                "gc.max_total_size": "",
                "gc.min_free_size": "",
                "target.root": "",
            }
        )
        self.assertEqual(rc, 1)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["mbx_budget"]["status"], "fail")

        rc, data, _, _ = self._run_check(
            extra_env={"MBX_CACHE_DIR": f"{self.vol}/mbx", "MBX_GC_MAX_TOTAL_SIZE": "40GiB"}
        )
        self.assertEqual(rc, 0)
        by_name = {c["name"]: c for c in data["checks"]}
        self.assertEqual(by_name["mbx_cache_dir"]["status"], "warn")
        self.assertEqual(by_name["mbx_budget"]["status"], "warn")

        # Failed `mbx settings get target.root` query must FAIL the check instead of being ignored.
        buf_out = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(self.volumes)}, clear=False),
            mock.patch.object(
                MOD,
                "run_cmd",
                side_effect=lambda cmd, *, check=False: (
                    subprocess.CompletedProcess(
                        cmd,
                        0,
                        plist_bytes(
                            {
                                "MountPoint": str(self.vol),
                                "FilesystemType": "apfs",
                                "DeviceIdentifier": "disk9s2",
                                "APFSContainerReference": "disk9",
                                "VolumeName": "TestBuildVol",
                            }
                        ),
                        b"",
                    )
                    if cmd[:3] == ["diskutil", "info", "-plist"]
                    else subprocess.CompletedProcess(
                        cmd,
                        0,
                        plist_bytes(
                            {
                                "Containers": [
                                    {
                                        "ContainerReference": "disk9",
                                        "Volumes": [
                                            {"DeviceIdentifier": "disk9s2", "Name": "TestBuildVol", "CapacityQuota": 60 * GIB}
                                        ],
                                    }
                                ]
                            }
                        ),
                        b"",
                    )
                    if cmd[:4] == ["diskutil", "apfs", "list", "-plist"]
                    else subprocess.CompletedProcess(cmd, 0, plist_bytes({"Snapshots": []}), b"")
                    if cmd[:4] == ["diskutil", "apfs", "listSnapshots", "-plist"]
                    else subprocess.CompletedProcess(cmd, 0, f"[Excluded]  {self.vol}\n".encode(), b"")
                ),
            ),
            mock.patch.object(MOD, "find_mbx_binary", return_value="/fake/mbx"),
            mock.patch.object(
                MOD,
                "query_mbx_setting",
                side_effect=lambda _b, k: (
                    (f"{self.vol}/mbx", "")
                    if k == "cache_dir"
                    else ("40GiB", "")
                    if k == "gc.max_total_size"
                    else (None, "exit status 1")
                    if k == "target.root"
                    else ("", "")
                ),
            ),
            mock.patch.object(
                os,
                "stat",
                side_effect=lambda p, *a, **kw: types.SimpleNamespace(
                    st_dev=100 if os.path.normpath(str(p)) == os.path.normpath(str(self.volumes)) else 200,
                    st_mode=0o040755,
                ),
            ),
            mock.patch.object(os, "statvfs", return_value=types.SimpleNamespace(f_frsize=4096, f_bavail=(50 * GIB) // 4096)),
            mock.patch("sys.stdout", buf_out),
        ):
            rc_err = MOD.main(["check", "--chezmoi-config", str(self.chezmoi_cfg), "--json"])
        self.assertEqual(rc_err, 1)
        data_err = json.loads(buf_out.getvalue())
        self.assertEqual({c["name"]: c["status"] for c in data_err["checks"]}["mbx_cache_dir"], "fail")
        self.assertIn("could not read effective target.root", {c["name"]: c["detail"] for c in data_err["checks"]}["mbx_cache_dir"])


class SetupAndMigrateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def test_setup_dry_run_first_time_apply_and_second_apply_idempotence(self):
        volumes = self.base / "Volumes"
        volumes.mkdir()
        vol = volumes / "TestBuildVol"
        cfg = self.base / "chezmoi.toml"
        cfg.write_text("", encoding="utf-8")

        state = {"created": False, "excluded": False}
        executed: list[list[str]] = []

        def fake_run_cmd(cmd, *, check=False):
            if cmd[:3] == ["diskutil", "info", "-plist"]:
                target = cmd[3]
                if target == "/System/Volumes/Data":
                    return subprocess.CompletedProcess(cmd, 0, plist_bytes({"APFSContainerReference": "disk9"}), b"")
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    plist_bytes(
                        {
                            "APFSContainerReference": "disk9",
                            "MountPoint": str(vol),
                            "FilesystemType": "apfs",
                            "DeviceIdentifier": "disk9s2",
                            "VolumeName": "TestBuildVol",
                        }
                    ),
                    b"",
                )
            if cmd[:4] == ["diskutil", "apfs", "list", "-plist"]:
                vols = []
                if state["created"]:
                    vols.append({"DeviceIdentifier": "disk9s2", "Name": "TestBuildVol", "CapacityQuota": 60 * GIB})
                return subprocess.CompletedProcess(
                    cmd, 0, plist_bytes({"Containers": [{"ContainerReference": "disk9", "Volumes": vols}]}), b""
                )
            if cmd[:2] == ["tmutil", "isexcluded"]:
                prefix = "[Excluded]" if state["excluded"] else "[Included]"
                return subprocess.CompletedProcess(cmd, 0, f"{prefix}  {vol}\n".encode(), b"")
            if cmd[:4] == ["diskutil", "apfs", "listSnapshots", "-plist"]:
                return subprocess.CompletedProcess(cmd, 0, plist_bytes({"Snapshots": []}), b"")
            raise AssertionError(cmd)

        real_stat = os.stat

        def fake_stat(path, *a, **kw):
            st = real_stat(path, *a, **kw)
            norm = os.path.normpath(str(path))
            if norm == os.path.normpath(str(volumes)):
                return types.SimpleNamespace(st_dev=100, st_mode=st.st_mode)
            if norm == os.path.normpath(str(vol)):
                return types.SimpleNamespace(st_dev=200, st_mode=st.st_mode)
            return st

        def fake_subproc_run(cmd, *a, **kw):
            executed.append(list(cmd))
            if cmd[:4] == ["sudo", "diskutil", "apfs", "addVolume"]:
                state["created"] = True
                vol.mkdir(exist_ok=True)
            elif cmd[:3] == ["sudo", "tmutil", "addexclusion"]:
                state["excluded"] = True
            return subprocess.CompletedProcess(cmd, 0)

        # 1. Dry-run executes nothing; `--quota '60 GiB'` passes exact byte count to diskutil.
        out = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(subprocess, "run", side_effect=fake_subproc_run),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch("sys.stdout", out),
        ):
            rc = MOD.main(["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--quota", "60 GiB"])
        self.assertEqual(rc, 0)
        self.assertEqual(executed, [])
        self.assertIn(f"diskutil apfs addVolume disk9 APFS TestBuildVol -quota {60 * GIB}", out.getvalue())

        # 1b. Smaller quota (`30GiB`) recommends a fitting budget (`20GiB`), and rejects `--budget 40GiB`.
        out_small = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(subprocess, "run", side_effect=fake_subproc_run),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch("sys.stdout", out_small),
        ):
            rc_small = MOD.main(["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--quota", "30GiB"])
        self.assertEqual(rc_small, 0)
        self.assertIn('maxTotalSize = "20GiB"', out_small.getvalue())

        err_bad_budget = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch("sys.stderr", err_bad_budget),
        ):
            rc_bad_budget = MOD.main(
                ["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--quota", "30GiB", "--budget", "40GiB"]
            )
        self.assertEqual(rc_bad_budget, 2)
        self.assertIn("below volume quota", err_bad_budget.getvalue())

        # 2. First-time --apply creates & excludes volume, runs REAL verify_setup_volume, and succeeds BEFORE [data.mbx] exists!
        out2 = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(subprocess, "run", side_effect=fake_subproc_run),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch("sys.stdout", out2),
        ):
            rc2 = MOD.main(["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--quota", "60GiB", "--apply"])
        self.assertEqual(rc2, 0)
        self.assertEqual(
            executed,
            [
                ["sudo", "diskutil", "apfs", "addVolume", "disk9", "APFS", "TestBuildVol", "-quota", str(60 * GIB)],
                ["sudo", "-v"],
                ["sudo", "tmutil", "addexclusion", "-v", str(vol)],
            ],
        )
        self.assertIn("[PASS] tm_excluded", out2.getvalue())
        self.assertIn("Volume setup is ready", out2.getvalue())

        # 3. Second --apply is idempotent (runs zero privileged commands).
        executed.clear()
        out3 = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(subprocess, "run", side_effect=fake_subproc_run),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch("sys.stdout", out3),
        ):
            rc3 = MOD.main(["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--quota", "60GiB", "--apply"])
        self.assertEqual(rc3, 0)
        self.assertEqual(executed, [])

        # 4. When chezmoi.toml points to a DIFFERENT volume, setup for TestBuildVol prints the update snippet.
        cfg.write_text('[data.mbx]\ncacheDir = "/Volumes/OldVol/mbx"\nmaxTotalSize = "40GiB"\n', encoding="utf-8")
        out4 = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(subprocess, "run", side_effect=fake_subproc_run),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch("sys.stdout", out4),
        ):
            rc4 = MOD.main(["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--quota", "60GiB", "--apply"])
        self.assertEqual(rc4, 0)
        self.assertIn(f'cacheDir = "{vol}/mbx"', out4.getvalue())

        # 5. When cacheDir already matches but declared maxTotalSize >= quota, setup --apply prints the warning and replacement budget.
        cfg.write_text(f'[data.mbx]\ncacheDir = "{vol}/mbx"\nmaxTotalSize = "60GiB"\n', encoding="utf-8")
        out5 = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(subprocess, "run", side_effect=fake_subproc_run),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch("sys.stdout", out5),
        ):
            rc5 = MOD.main(["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--apply"])
        self.assertEqual(rc5, 0)
        self.assertIn("[WARN] declared_budget:", out5.getvalue())
        self.assertIn("does not fit below volume quota", out5.getvalue())
        self.assertIn('maxTotalSize = "40GiB"', out5.getvalue())

    def test_setup_refuses_replacement_volume_with_changed_device_or_uuid(self):
        volumes = self.base / "Volumes"
        volumes.mkdir()
        vol = volumes / "TestBuildVol"
        vol.mkdir()
        cfg = self.base / "chezmoi.toml"
        cfg.write_text("", encoding="utf-8")

        calls = {"apfs_list": 0}
        executed: list[list[str]] = []

        def fake_run_cmd(cmd, *, check=False):
            if cmd[:3] == ["diskutil", "info", "-plist"]:
                if cmd[3] == "/System/Volumes/Data":
                    return subprocess.CompletedProcess(cmd, 0, plist_bytes({"APFSContainerReference": "disk9"}), b"")
                dev = "disk9s2" if calls["apfs_list"] <= 1 else "disk9s8"
                uuid = "UUID-ORIG" if calls["apfs_list"] <= 1 else "UUID-SWAPPED"
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    plist_bytes(
                        {
                            "APFSContainerReference": "disk9",
                            "MountPoint": str(vol),
                            "FilesystemType": "apfs",
                            "DeviceIdentifier": dev,
                            "VolumeName": "TestBuildVol",
                            "VolumeUUID": uuid,
                        }
                    ),
                    b"",
                )
            if cmd[:4] == ["diskutil", "apfs", "list", "-plist"]:
                calls["apfs_list"] += 1
                dev = "disk9s2" if calls["apfs_list"] == 1 else "disk9s8"
                uuid = "UUID-ORIG" if calls["apfs_list"] == 1 else "UUID-SWAPPED"
                payload = {
                    "Containers": [
                        {
                            "ContainerReference": "disk9",
                            "Volumes": [
                                {
                                    "DeviceIdentifier": dev,
                                    "APFSVolumeUUID": uuid,
                                    "Name": "TestBuildVol",
                                    "CapacityQuota": 60 * GIB,
                                }
                            ],
                        }
                    ]
                }
                return subprocess.CompletedProcess(cmd, 0, plist_bytes(payload), b"")
            if cmd[:2] == ["tmutil", "isexcluded"]:
                return subprocess.CompletedProcess(cmd, 0, f"[Included]  {vol}\n".encode(), b"")
            raise AssertionError(cmd)

        real_stat = os.stat

        def fake_stat(path, *a, **kw):
            st = real_stat(path, *a, **kw)
            norm = os.path.normpath(str(path))
            if norm == os.path.normpath(str(volumes)):
                return types.SimpleNamespace(st_dev=100, st_mode=st.st_mode)
            if norm == os.path.normpath(str(vol)):
                return types.SimpleNamespace(st_dev=200, st_mode=st.st_mode)
            return st

        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(
                subprocess,
                "run",
                side_effect=lambda cmd, *a, **kw: (executed.append(list(cmd)), subprocess.CompletedProcess(cmd, 0))[1],
            ),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch("sys.stdout", io.StringIO()),
            mock.patch("sys.stderr", err),
        ):
            rc = MOD.main(["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--apply"])
        self.assertEqual(rc, 1)
        self.assertEqual(executed, [["sudo", "-v"]])
        self.assertIn("APFS device changed from 'disk9s2' to 'disk9s8'", err.getvalue())

    def test_setup_fails_closed_if_post_create_apfs_lookup_fails(self):
        volumes = self.base / "Volumes"
        volumes.mkdir()
        vol = volumes / "TestBuildVol"
        cfg = self.base / "chezmoi.toml"
        cfg.write_text("", encoding="utf-8")

        calls = {"apfs_list": 0}
        executed: list[list[str]] = []

        def fake_run_cmd(cmd, *, check=False):
            if cmd[:3] == ["diskutil", "info", "-plist"] and cmd[3] == "/System/Volumes/Data":
                return subprocess.CompletedProcess(cmd, 0, plist_bytes({"APFSContainerReference": "disk9"}), b"")
            if cmd[:4] == ["diskutil", "apfs", "list", "-plist"]:
                calls["apfs_list"] += 1
                if calls["apfs_list"] == 1:
                    return subprocess.CompletedProcess(
                        cmd, 0, plist_bytes({"Containers": [{"ContainerReference": "disk9", "Volumes": []}]}), b""
                    )
                # Post-creation lookup fails -> must abort BEFORE tmutil addexclusion!
                return subprocess.CompletedProcess(cmd, 1, b"", b"transient diskutil failure")
            raise AssertionError(cmd)

        def fake_subproc(cmd, *a, **kw):
            executed.append(list(cmd))
            if cmd[:4] == ["sudo", "diskutil", "apfs", "addVolume"]:
                vol.mkdir(exist_ok=True)
            return subprocess.CompletedProcess(cmd, 0)

        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(subprocess, "run", side_effect=fake_subproc),
            mock.patch("sys.stdout", io.StringIO()),
            mock.patch("sys.stderr", err),
        ):
            rc = MOD.main(["setup", "--volume-name", "TestBuildVol", "--chezmoi-config", str(cfg), "--apply"])
        self.assertEqual(rc, 1)
        self.assertEqual(
            executed,
            [["sudo", "diskutil", "apfs", "addVolume", "disk9", "APFS", "TestBuildVol", "-quota", str(60 * GIB)]],
        )
        self.assertIn("could not identify newly created APFS volume", err.getvalue())

    def test_setup_refuses_duplicate_volume_name_in_other_container(self):
        volumes = self.base / "Volumes"
        volumes.mkdir()
        vol = volumes / "SharedLabel"
        vol.mkdir()
        cfg = self.base / "chezmoi.toml"
        cfg.write_text("", encoding="utf-8")

        executed: list[list[str]] = []

        def fake_run_cmd(cmd, *, check=False):
            if cmd[:3] == ["diskutil", "info", "-plist"]:
                if cmd[3] == "/System/Volumes/Data":
                    return subprocess.CompletedProcess(cmd, 0, plist_bytes({"APFSContainerReference": "disk3"}), b"")
                # Mount point belongs to EXTERNAL disk5, NOT startup disk3!
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    plist_bytes(
                        {
                            "APFSContainerReference": "disk5",
                            "MountPoint": str(vol),
                            "FilesystemType": "apfs",
                            "DeviceIdentifier": "disk5s1",
                            "VolumeName": "SharedLabel",
                        }
                    ),
                    b"",
                )
            if cmd[:4] == ["diskutil", "apfs", "list", "-plist"]:
                payload = {
                    "Containers": [
                        {"ContainerReference": "disk5", "Volumes": [{"DeviceIdentifier": "disk5s1", "Name": "SharedLabel", "CapacityQuota": 0}]},
                        {"ContainerReference": "disk3", "Volumes": [{"DeviceIdentifier": "disk3s9", "Name": "SharedLabel", "CapacityQuota": 60 * GIB}]},
                    ]
                }
                return subprocess.CompletedProcess(cmd, 0, plist_bytes(payload), b"")
            raise AssertionError(cmd)

        real_stat = os.stat

        def fake_stat(path, *a, **kw):
            st = real_stat(path, *a, **kw)
            norm = os.path.normpath(str(path))
            if norm == os.path.normpath(str(volumes)):
                return types.SimpleNamespace(st_dev=100, st_mode=st.st_mode)
            if norm == os.path.normpath(str(vol)):
                return types.SimpleNamespace(st_dev=300, st_mode=st.st_mode)
            return st

        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"MBX_VOLUMES_ROOT": str(volumes)}),
            mock.patch.object(MOD, "run_cmd", side_effect=fake_run_cmd),
            mock.patch.object(subprocess, "run", side_effect=lambda cmd, *a, **kw: executed.append(cmd)),
            mock.patch.object(os, "stat", side_effect=fake_stat),
            mock.patch("sys.stderr", err),
        ):
            rc = MOD.main(
                ["setup", "--volume-name", "SharedLabel", "--container", "disk3", "--chezmoi-config", str(cfg), "--apply"]
            )
        self.assertEqual(rc, 1)
        self.assertEqual(executed, [])
        self.assertIn("belongs to APFS container 'disk5', expected 'disk3'", err.getvalue())

    def test_active_rust_build_processes_catches_absolute_paths_and_fails_closed(self):
        fake_ps = (
            "  101 /sbin/launchd\n"
            "  202 /Users/example/.cargo/bin/cargo\n"
            "  303 /Applications/Visual Studio Code.app/Contents/MacOS/Electron\n"
            "  404 /opt/homebrew/opt/mbx/bin/mbx\n"
        )
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(["ps"], 0, fake_ps, "")):
            procs, err = MOD.active_rust_build_processes()
        self.assertIsNone(err)
        self.assertEqual(len(procs), 2)
        self.assertIn("202 /Users/example/.cargo/bin/cargo", procs)
        self.assertIn("404 /opt/homebrew/opt/mbx/bin/mbx", procs)

        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(["ps"], 1, "", "ps denied")):
            procs_err, err_msg = MOD.active_rust_build_processes()
        self.assertEqual(procs_err, [])
        self.assertIsNotNone(err_msg)
        self.assertIn("ps failed", err_msg)

    def test_migrate_targets_safety_guards_and_toctou(self):
        old_cache = self.base / "old-cache/targets"
        new_cache = self.base / "new-cache/targets"
        live_old_dir = old_cache / "v1/live-hash"
        live_old_dir.mkdir(parents=True)
        live_new_dir = new_cache / "v1/new-hash"
        live_new_dir.mkdir(parents=True)

        ws = self.base / "workspaces"
        (ws / "proj-dangling").mkdir(parents=True)
        dangling_link = ws / "proj-dangling/target"
        dangling_link.symlink_to(old_cache / "v1/pruned-hash")

        (ws / "proj-race").mkdir(parents=True)
        race_dest = old_cache / "v1/race-hash"
        race_link = ws / "proj-race/target"
        race_link.symlink_to(race_dest)

        (ws / "proj-live-old").mkdir(parents=True)
        live_old_link = ws / "proj-live-old/target"
        live_old_link.symlink_to(live_old_dir)

        (ws / "proj-new").mkdir(parents=True)
        new_link = ws / "proj-new/target"
        new_link.symlink_to(live_new_dir)

        (ws / "proj-real-dir/target").mkdir(parents=True)

        # Symlink inside old_cache redirecting outside old_cache must NOT be eligible for removal!
        outside_dir = self.base / "outside"
        outside_dir.mkdir()
        (old_cache / "alias").symlink_to(outside_dir)
        (ws / "proj-alias-escape").mkdir(parents=True)
        alias_escape_link = ws / "proj-alias-escape/target"
        alias_escape_link.symlink_to(old_cache / "alias/missing-leaf")

        def fake_mbx_new(_bin, key):
            if key == "cache_dir":
                return str(self.base / "new-cache"), ""
            if key == "target.root":
                return "", ""
            return "", ""

        # Fails closed if mbx binary cannot be resolved.
        err_no_mbx = io.StringIO()
        with (
            mock.patch.object(MOD, "find_mbx_binary", return_value=None),
            mock.patch("sys.stderr", err_no_mbx),
        ):
            rc_no_mbx = MOD.main(["migrate-targets", str(ws), "--old-cache", str(old_cache)])
        self.assertEqual(rc_no_mbx, 1)
        self.assertIn("could not verify active mbx", err_no_mbx.getvalue())

        # Rejects overlap with configured target.root even when cache_dir differs!
        err_tr = io.StringIO()
        with (
            mock.patch.object(MOD, "find_mbx_binary", return_value="/fake/mbx"),
            mock.patch.object(
                MOD,
                "query_mbx_setting",
                side_effect=lambda _b, k: (str(self.base / "new-cache"), "") if k == "cache_dir" else (str(old_cache), ""),
            ),
            mock.patch("sys.stderr", err_tr),
        ):
            rc_tr = MOD.main(["migrate-targets", str(ws), "--old-cache", str(old_cache)])
        self.assertEqual(rc_tr, 1)
        self.assertIn("overlaps active mbx path", err_tr.getvalue())

        # Case-insensitive overlap helper catches mixed-case APFS spellings.
        self.assertTrue(
            MOD.paths_overlap("/Users/Example/Library/Caches/mbx/targets", "/users/example/library/caches/mbx", case_insensitive=True)
        )

        # Dry run touches nothing.
        out = io.StringIO()
        with (
            mock.patch.object(MOD, "find_mbx_binary", return_value="/fake/mbx"),
            mock.patch.object(MOD, "query_mbx_setting", side_effect=fake_mbx_new),
            mock.patch("sys.stdout", out),
        ):
            rc = MOD.main(["migrate-targets", str(ws), "--old-cache", str(old_cache)])
        self.assertEqual(rc, 0)
        self.assertTrue(dangling_link.is_symlink())
        self.assertIn("dangling target symlinks (break Cargo in mbx 1.30.0): 2", out.getvalue())

        # Refuses --apply when ps detects an absolute-path cargo process.
        err_busy = io.StringIO()
        with (
            mock.patch.object(MOD, "find_mbx_binary", return_value="/fake/mbx"),
            mock.patch.object(MOD, "query_mbx_setting", side_effect=fake_mbx_new),
            mock.patch.object(
                subprocess,
                "run",
                return_value=subprocess.CompletedProcess(["ps"], 0, "555 /Users/example/.cargo/bin/cargo\n", ""),
            ),
            mock.patch("sys.stderr", err_busy),
            mock.patch("sys.stdout", io.StringIO()),
        ):
            rc_busy = MOD.main(["migrate-targets", str(ws), "--old-cache", str(old_cache), "--apply"])
        self.assertEqual(rc_busy, 1)
        self.assertIn("active Rust/mbx build processes", err_busy.getvalue())
        self.assertTrue(dangling_link.is_symlink())

        # TOCTOU: simulate race_link becoming live between initial scan and unlink; only dangling_link is removed!
        real_inspect = MOD._inspect_target_link
        race_seen = {"count": 0}

        def toctou_inspect(link: Path, oc: str):
            if link == race_link:
                race_seen["count"] += 1
                if race_seen["count"] == 2:
                    race_dest.mkdir(parents=True, exist_ok=True)
            return real_inspect(link, oc)

        err_apply = io.StringIO()
        with (
            mock.patch.object(MOD, "find_mbx_binary", return_value="/fake/mbx"),
            mock.patch.object(MOD, "query_mbx_setting", side_effect=fake_mbx_new),
            mock.patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess(["ps"], 0, "1 /sbin/launchd\n", "")
            ),
            mock.patch.object(MOD, "_inspect_target_link", side_effect=toctou_inspect),
            mock.patch("sys.stdout", io.StringIO()),
            mock.patch("sys.stderr", err_apply),
        ):
            rc_apply = MOD.main(["migrate-targets", str(ws), "--old-cache", str(old_cache), "--apply"])
        self.assertEqual(rc_apply, 0)
        self.assertFalse(dangling_link.is_symlink())
        self.assertTrue(race_link.is_symlink(), "link that became live before unlink must be preserved")
        self.assertIn("state changed to live", err_apply.getvalue())
        self.assertTrue(live_old_link.is_symlink())
        self.assertTrue(new_link.is_symlink())
        self.assertTrue(alias_escape_link.is_symlink(), "link escaping old_cache via symlink must be preserved")
        self.assertTrue((ws / "proj-real-dir/target").is_dir())


@unittest.skipUnless(sys.platform == "darwin", "macOS mise + cargo-guard integration test")
class NativeMiseCargoGuardIntegration(unittest.TestCase):
    def test_real_mise_wrapper_routes_through_cargo_guard(self):
        mise = shutil.which("mise")
        chezmoi = shutil.which("chezmoi")
        if not mise or not chezmoi:
            self.skipTest("mise and chezmoi required")
        mbx_probe = subprocess.run([mise, "which", "mbx"], text=True, capture_output=True)
        if mbx_probe.returncode != 0 or not mbx_probe.stdout.strip():
            self.skipTest("mbx not installed in mise")
        mbx_bin = mbx_probe.stdout.strip()

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            fake_home = td / "home"
            (fake_home / "Library/Application Support").mkdir(parents=True)
            (fake_home / "Library").chmod(0o700)
            (fake_home / "Library/Application Support").chmod(0o700)
            cfg = td / "chezmoi.toml"
            cfg.write_text(
                '[data]\nprofile = "standalone"\nname = "CI"\nemail = "ci@example.com"\n'
                'signingMethod = "none"\nsigningKey = ""\nsshAgent = "system"\nbootstrap = false\n'
                '[data.modules]\ndesktop = false\ngit = false\nagents = false\ntools = true\n'
                'runtimes = false\ntools-re = false\nshell = false\nprompt = false\n'
                'terminal = false\neditor = false\npackages = false\n'
                '[data.mbx]\ncacheDir = "/Volumes/NonExistentMbxGuardCITest/mbx"\nmaxTotalSize = "40GiB"\n',
                encoding="utf-8",
            )
            override = json.dumps({"chezmoi": {"os": "darwin", "arch": "arm64"}})
            subprocess.run(
                [
                    chezmoi,
                    "-S", str(ROOT), "-D", str(fake_home), "-c", str(cfg),
                    "--persistent-state", str(td / "state.boltdb"),
                    "--cache", str(td / "cz-cache"), "--no-tty",
                    "--override-data", override,
                    "apply", "--exclude", "scripts", "--force",
                ],
                check=True,
                capture_output=True,
                text=True,
            )

            # Build an isolated mise command-wrapper pointing at the deployed cargo-guard.
            mise_data = td / "mise-data"
            guard_path = fake_home / ".local/share/mbx/cargo-guard"
            self.assertTrue(guard_path.is_file())
            (fake_home / ".config/mise/config.toml").write_text("", encoding="utf-8")
            (fake_home / ".config/mise/conf.d/mbx.toml").write_text(
                f'[wrappers.cargo]\ncommand = "{guard_path}"\nenv = {{ MBX_CARGO_SHIM_MODE = "1" }}\n',
                encoding="utf-8",
            )

            real_cargo_dirs = [
                d for d in os.environ.get("PATH", "").split(os.pathsep)
                if d and "command-wrappers" not in d and not d.rstrip("/").endswith("mise/shims") and (Path(d) / "cargo").is_file()
            ]
            cargo_bin_fallback = os.path.expanduser("~/.cargo/bin")
            if (Path(cargo_bin_fallback) / "cargo").is_file() and cargo_bin_fallback not in real_cargo_dirs:
                real_cargo_dirs.append(cargo_bin_fallback)
            cargo_path_part = os.pathsep.join(real_cargo_dirs)
            base_path = f"{mise_data}/command-wrappers/bin" + (f":{cargo_path_part}" if cargo_path_part else "") + ":/opt/homebrew/bin:/usr/bin:/bin"
            env = {
                "HOME": str(fake_home),
                "USER": os.environ.get("USER", "ci"),
                "XDG_CONFIG_HOME": str(fake_home / ".config"),
                "MISE_DATA_DIR": str(mise_data),
                "MISE_CACHE_DIR": str(td / "mc"),
                "MISE_STATE_DIR": str(td / "ms"),
                "MISE_CONFIG_DIR": str(fake_home / ".config/mise"),
                "MISE_TRUSTED_CONFIG_PATHS": str(fake_home / ".config/mise"),
                "MISE_CEILING_PATHS": str(td),
                "RUSTUP_HOME": os.path.expanduser("~/.rustup"),
                "CARGO_HOME": os.path.expanduser("~/.cargo"),
                "PATH": base_path,
            }
            subprocess.run([mise, "reshim"], cwd=td, env=env, check=True, capture_output=True, text=True)
            (mise_data / "shims").mkdir(parents=True, exist_ok=True)
            (mise_data / "shims/mbx").symlink_to(mbx_bin)
            cw_cargo = mise_data / "command-wrappers/bin/cargo"
            self.assertTrue(cw_cargo.is_file())

            # Unmounted volume fails fast through real mise wrapper with explicit mount guidance (not Permission denied).
            res_fail = subprocess.run([str(cw_cargo), "check"], cwd=td, env=env, text=True, capture_output=True)
            self.assertEqual(res_fail.returncode, 1)
            self.assertIn("is not mounted", res_fail.stderr)
            self.assertNotIn("Permission denied", res_fail.stderr)

            # Version/help queries still pass through cleanly even while unmounted.
            if real_cargo_dirs:
                res_ver = subprocess.run([str(cw_cargo), "--version"], cwd=td, env=env, text=True, capture_output=True)
                self.assertEqual(res_ver.returncode, 0, res_ver.stderr)
                self.assertIn("cargo", res_ver.stdout)


if __name__ == "__main__":
    unittest.main()
