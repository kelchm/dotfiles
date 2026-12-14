"""Tests for declarative macOS Time Machine exclusions, tm-exclusions CLI, and daily SQLite backups."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHEZMOI = os.environ.get("CHEZMOI") or shutil.which("chezmoi")
BASH = "/bin/bash" if Path("/bin/bash").is_file() else (shutil.which("bash") or "bash")
DEFAULTS = tomllib.loads((ROOT / "home/.chezmoidata.toml").read_text(encoding="utf-8"))["dotfiles"]["profiles"]
MANIFEST_PATH = ROOT / "home/dot_config/timemachine/exclusions.toml"
TM_CLI = ROOT / "home/dot_local/bin/executable_tm-exclusions"
BACKUP_SCRIPT = ROOT / "home/dot_local/bin/executable_backup-sqlite-dbs.sh"
SCRIPT_09 = ROOT / "home/.chezmoiscripts/run_onchange_after_09-load-sqlite-backup-agent-darwin.sh.tmpl"
SCRIPT_10 = ROOT / "home/.chezmoiscripts/run_onchange_after_10-configure-timemachine-darwin.sh.tmpl"


def load_tm_module():
    loader = importlib.machinery.SourceFileLoader("tm_exclusions", str(TM_CLI))
    spec = importlib.util.spec_from_loader("tm_exclusions", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["tm_exclusions"] = mod
    loader.exec_module(mod)
    return mod


TM = load_tm_module()

BACKED_UP_DBS = {
    "t3-statev2": "~/.t3/userdata/statev2.sqlite",
    "codex-thread-history-1": "~/.codex/thread_history_1.sqlite",
    "opencode": "~/.local/share/opencode/opencode.db",
}


class ManifestSchemaTests(unittest.TestCase):
    def test_repo_manifest_loads_and_filters_by_host(self):
        fake_home = "/Users/tester"
        hyperion = TM.load_manifest(MANIFEST_PATH, host="hyperion", home=fake_home)
        persephone = TM.load_manifest(MANIFEST_PATH, host="persephone", home=fake_home)
        other = TM.load_manifest(MANIFEST_PATH, host="other-mac", home=fake_home)

        hyperion_paths = {e.raw_path for e in hyperion}
        persephone_paths = {e.raw_path for e in persephone}
        other_paths = {e.raw_path for e in other}

        # Host-specific entries appear only on their owning host.
        for host_only in (
            "/Volumes/RustBuildCache",
            "/private/var/lib/linux-builder/nixos.qcow2",
            "~/.lmstudio/models",
            "~/Music/ritornel-library",
            "~/Library/Application Support/Ritornel/library.db",
        ):
            self.assertIn(host_only, hyperion_paths)
            self.assertNotIn(host_only, persephone_paths)
            self.assertNotIn(host_only, other_paths)

        for persephone_only in (
            "~/.ollama/models",
            "~/Library/Application Support/Steam/steamapps",
            "~/Library/Application Support/Autodesk/webdeploy",
            "~/.platformio/packages",
            "~/Library/Application Support/BambuStudio/log",
            "~/Library/Application Support/Ritornel/cache",
        ):
            self.assertIn(persephone_only, persephone_paths)
            self.assertNotIn(persephone_only, hyperion_paths)
            self.assertNotIn(persephone_only, other_paths)

        # Key shared exclusions exist on every host.
        for shared in (
            "~/.cache",
            "~/Library/pnpm",
            "~/.cargo/registry",
            "~/.cargo/git",
            "~/.cargo/advisory-dbs",
            "~/.rustup",
            "~/.npm",
            "~/.bun",
            "~/.local/share/mise/installs",
            "~/.local/share/mise/http-tarballs",
            "~/Library/Developer/Xcode/DerivedData",
            "~/Library/Developer/CoreSimulator",
            "~/Library/Application Support/Spotify/PersistentCache",
            "~/Library/Roon/Cache",
            "~/Library/Application Support/Claude/vm_bundles",
            "~/Library/Application Support/Claude/Cache",
            "~/Library/Application Support/Claude/Code Cache",
            "~/Library/Application Support/Claude/claude-code-vm",
            "/Library/Application Support/Logi/LogiOptionsPlus/depots",
            "/Library/Application Support/Logi/LogiOptionsPlus/cache",
            "~/Library/Application Support/discord/Cache",
            "~/.t3/worktrees",
            "~/.t3/caches",
            "~/.t3/scratch",
            "~/.t3/tools",
            "~/.t3/userdata/speech/models",
            "~/.t3/userdata/logs",
            "~/.t3/userdata/browser-artifacts",
            "~/Library/Application Support/t3code-v2/Cache",
            "~/Library/Application Support/t3code-v2/Code Cache",
            "~/.codex/cache",
            "~/Library/Application Support/Codex/artifact-sessions/runtime-generations",
            "~/.codex/logs_2.sqlite",
            "~/.t3/userdata/statev2.sqlite",
            "~/.codex/thread_history_1.sqlite",
            "~/.local/share/opencode/opencode.db",
        ):
            self.assertIn(shared, other_paths)

        # Discord cache must be fixed (-p) due to macOS App Data Protection (com.apple.macl).
        discord_entry = next(e for e in other if e.raw_path == "~/Library/Application Support/discord/Cache")
        self.assertEqual(discord_entry.mode, "fixed")

        # User state, Cargo config/credentials, legacy frozen state.sqlite, unverified
        # IndexedDB, and daily backup target are never excluded wholesale.
        for protected in (
            "~/.cargo",
            "~/.t3",
            "~/.t3/userdata",
            "~/.t3/userdata/state.sqlite",
            "~/Library/Application Support/t3code-v2/IndexedDB",
            "~/Backups",
            "~/Backups/sqlite-daily",
        ):
            self.assertNotIn(protected, hyperion_paths)
            self.assertNotIn(protected, persephone_paths)

    def test_wal_expansion_and_backed_up_db_alignment(self):
        entries = TM.load_manifest(MANIFEST_PATH, host="hyperion", home="/Users/tester")
        live_dbs = {e.raw_path: e for e in entries if e.category == "live_databases"}
        script_text = BACKUP_SCRIPT.read_text(encoding="utf-8")

        self.assertEqual(set(live_dbs), set(BACKED_UP_DBS.values()))
        for name, raw_path in BACKED_UP_DBS.items():
            rel = raw_path[2:]
            self.assertIn(f'"{name}:{rel}"', script_text)
            self.assertIn(raw_path, live_dbs)
            entry = live_dbs[raw_path]
            self.assertEqual(entry.mode, "fixed")
            self.assertTrue(entry.wal)
            self.assertEqual(entry.backup_prefix, name)
            self.assertEqual(
                entry.target_paths(),
                [
                    f"/Users/tester/{rel}",
                    f"/Users/tester/{rel}-wal",
                    f"/Users/tester/{rel}-shm",
                ],
            )

    def test_schema_validation_rejects_invalid_entries(self):
        bad_cases = [
            ('[[caches.sticky]]\npath = "~/.cache"\n', "reason is required"),
            ('[[caches.sticky]]\npath = "~/.cache"\nreason = "   "\n', "reason is required"),
            ('[[caches.sticky]]\npath = "relative/path"\nreason = "nope"\n', "must be absolute"),
            ('[[caches.sticky]]\npath = "~/.cache"\nreason = "bad wal"\nwal = true\n', "only valid on fixed"),
            ('[[caches.sticky]]\npath = "~/.cache"\nreason = "bad date"\nadded = "2026-13-99"\n', "not a valid calendar date"),
            ('[[caches.sticky]]\npath = "~/.cache"\nreason = "unknown"\nextra = 1\n', "unknown field"),
            ('[[caches.bogus]]\npath = "~/.cache"\nreason = "bad mode"\n', "unknown mode"),
            ('[[hosts.Hyperion.fixed]]\npath = "~/.lmstudio"\nreason = "uppercase host"\n', "must be lowercase"),
            (
                '[[caches.sticky]]\npath = "~/.cache"\nreason = "one"\n'
                '[[agents.sticky]]\npath = "~/.cache"\nreason = "two"\n',
                "duplicate sticky exclusion",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (body, expected) in enumerate(bad_cases):
                with self.subTest(case=idx, expected=expected):
                    p = Path(tmp) / f"bad-{idx}.toml"
                    p.write_text(body, encoding="utf-8")
                    with self.assertRaises(TM.ManifestError) as ctx:
                        TM.load_manifest(p, host="hyperion", home="/Users/tester")
                    self.assertIn(expected, str(ctx.exception))

    def test_brewfile_includes_zstd(self):
        brewfile = (ROOT / "home/dot_config/packages/Brewfile").read_text(encoding="utf-8")
        self.assertIn('brew "zstd"', brewfile)


@unittest.skipIf(os.name == "nt", "macOS CLI tests require POSIX environment")
class TmExclusionsCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.manifest = self.home / ".config/timemachine/exclusions.toml"
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(
            '[[caches.sticky]]\n'
            'path = "~/.cache"\n'
            'reason = "XDG cache"\n'
            'backup = "reproducible"\n'
            'added = "2026-12-13"\n\n'
            '[[caches.sticky]]\n'
            'path = "~/.absent-cache"\n'
            'reason = "Absent on this host"\n\n'
            '[[live_databases.fixed]]\n'
            'path = "~/.t3/userdata/statev2.sqlite"\n'
            'wal = true\n'
            'reason = "Live SQLite DB"\n'
            'backup = "daily zstd snapshot"\n'
            'notes = "Needs -p"\n\n'
            '[[hosts.hyperion.volumes]]\n'
            f'path = "{self.base / "Volumes/RustBuildCache"}"\n'
            'reason = "Dedicated build volume"\n\n'
            '[[hosts.other.fixed]]\n'
            'path = "/opt/other-only"\n'
            'reason = "Only on other host"\n',
            encoding="utf-8",
        )

    def make_stubs(self, *, skip_paths=None, volume_uuids=None, sticky=None, mdfind_paths=None, vol_uuid="VOL-UUID-1"):
        bins = self.base / "stubs"
        bins.mkdir(exist_ok=True)
        state_file = self.base / "tm-state.json"
        calls_file = self.base / "tm-calls.jsonl"
        plist_file = self.base / "com.apple.TimeMachine.plist"

        state = {
            "sticky": list(sticky or []),
            "fixed": list(skip_paths or []),
            "volumes": list(volume_uuids or []),
            "vol_uuid": vol_uuid,
        }
        state_file.write_text(json.dumps(state), encoding="utf-8")
        with plist_file.open("wb") as f:
            plistlib.dump({"SkipPaths": state["fixed"], "ExcludedVolumeUUIDs": state["volumes"]}, f)

        (bins / "tmutil").write_text(
            f"#!{sys.executable}\n"
            "import json, os, plistlib, sys\n"
            "state_path, calls_path, plist_path = os.environ['TM_STATE'], os.environ['TM_CALLS'], os.environ['TM_PREFS_PLIST']\n"
            "args = sys.argv[1:]\n"
            "with open(calls_path, 'a') as f: f.write(json.dumps({'cmd': 'tmutil', 'args': args}) + '\\n')\n"
            "state = json.loads(open(state_path).read())\n"
            "if args[:1] == ['isexcluded']:\n"
            "    p = args[1]\n"
            "    norm = os.path.realpath(p)\n"
            "    all_excl = {os.path.realpath(x) for x in state['sticky'] + state['fixed']} | set(state['sticky'] + state['fixed'])\n"
            "    vol_hit = state['vol_uuid'] in state['volumes'] and p.endswith('RustBuildCache')\n"
            "    if not os.path.exists(p): print(f'[UNKNOWN]   {p}')\n"
            "    elif p in all_excl or norm in all_excl or vol_hit: print(f'[Excluded]  {p}')\n"
            "    else: print(f'[Included]  {p}')\n"
            "elif args[:2] == ['addexclusion', '-p']:\n"
            "    for p in args[2:]:\n"
            "        if p not in state['fixed']: state['fixed'].append(p)\n"
            "    open(state_path, 'w').write(json.dumps(state))\n"
            "    with open(plist_path, 'wb') as f: plistlib.dump({'SkipPaths': state['fixed'], 'ExcludedVolumeUUIDs': state['volumes']}, f)\n"
            "elif args[:2] == ['addexclusion', '-v']:\n"
            "    if state['vol_uuid'] not in state['volumes']: state['volumes'].append(state['vol_uuid'])\n"
            "    open(state_path, 'w').write(json.dumps(state))\n"
            "    with open(plist_path, 'wb') as f: plistlib.dump({'SkipPaths': state['fixed'], 'ExcludedVolumeUUIDs': state['volumes']}, f)\n"
            "elif args[:1] == ['addexclusion']:\n"
            "    for p in args[1:]:\n"
            "        if p not in state['sticky']: state['sticky'].append(p)\n"
            "    open(state_path, 'w').write(json.dumps(state))\n"
            "else: raise SystemExit(2)\n",
            encoding="utf-8",
        )
        (bins / "tmutil").chmod(0o755)

        (bins / "diskutil").write_text(
            f"#!{sys.executable}\n"
            "import json, os, plistlib\n"
            "state = json.loads(open(os.environ['TM_STATE']).read())\n"
            "sys.stdout.buffer.write(plistlib.dumps({'VolumeUUID': state['vol_uuid']}))\n"
            .replace("import json", "import json, sys"),
            encoding="utf-8",
        )
        (bins / "diskutil").chmod(0o755)

        mdfind_out = "\n".join(mdfind_paths or []) + ("\n" if mdfind_paths else "")
        (bins / "mdfind").write_text(
            f"#!{sys.executable}\n"
            f"print({mdfind_out!r}, end='')\n",
            encoding="utf-8",
        )
        (bins / "mdfind").chmod(0o755)

        (bins / "sudo").write_text(
            f"#!{sys.executable}\n"
            "import json, os, subprocess, sys\n"
            "with open(os.environ['TM_CALLS'], 'a') as f: f.write(json.dumps({'cmd': 'sudo', 'args': sys.argv[1:]}) + '\\n')\n"
            "raise SystemExit(subprocess.call(sys.argv[1:]))\n",
            encoding="utf-8",
        )
        (bins / "sudo").chmod(0o755)

        env = {
            "HOME": str(self.home),
            "PATH": f"{bins}:/usr/bin:/bin",
            "TM_EXCLUSIONS_CONFIG": str(self.manifest),
            "TM_EXCLUSIONS_HOST": "hyperion",
            "TM_PREFS_PLIST": str(plist_file),
            "TM_STATE": str(state_file),
            "TM_CALLS": str(calls_file),
        }
        return env, state_file, calls_file, plist_file

    def run_cli(self, *args, env):
        return subprocess.run(
            [sys.executable, str(TM_CLI), *args],
            env=env,
            text=True,
            capture_output=True,
        )

    def test_list_and_verbose_output(self):
        env, _, _, _ = self.make_stubs()
        res = self.run_cli("list", "--verbose", env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("[caches]", res.stdout)
        self.assertIn("fixed+wal ~/.t3/userdata/statev2.sqlite", res.stdout)
        self.assertIn("backup: daily zstd snapshot", res.stdout)
        self.assertIn("notes:  Needs -p", res.stdout)
        self.assertIn("[hosts.hyperion]", res.stdout)
        self.assertNotIn("/opt/other-only", res.stdout)

    def test_status_untracked_noise_filter_and_apply_flow(self):
        cache = self.home / ".cache"
        cache.mkdir()
        db = self.home / ".t3/userdata/statev2.sqlite"
        db.parent.mkdir(parents=True)
        db.write_bytes(b"db")
        vol = self.base / "Volumes/RustBuildCache"
        vol.mkdir(parents=True)

        env, _, calls_file, _ = self.make_stubs(
            # Sticky-only DB must still show as MISSING fixed+wal!
            sticky=[str(db)],
            skip_paths=["/Library/UnexpectedFixed"],
            mdfind_paths=[
                str(vol / "mbx"),  # descendant of declared volume -> covered, not untracked
                str(self.home / "Library/HTTPStorages/com.apple.Spotlight"),  # noisy -> hidden by default
                str(self.home / "Library/Application Support/Codex/OptGuidePredictionModels/1"),  # noisy
                str(self.home / "Library/Application Support/Chromium/Default/History"),  # noisy leaf under App Support
                str(self.home / "Documents/History"),  # user dir named History must NOT be hidden
                str(self.home / "Music/ritornel-library"),  # notable untracked user exclusion
            ],
        )

        # 1. Status catches MISSING entries + notable untracked while hiding noise.
        st = self.run_cli("status", env=env)
        self.assertEqual(st.returncode, 1)
        self.assertIn("MISSING sticky    ~/.cache", st.stdout)
        self.assertIn("ABSENT  sticky    ~/.absent-cache", st.stdout)
        self.assertIn("MISSING fixed+wal ~/.t3/userdata/statev2.sqlite", st.stdout)
        self.assertIn("MISSING volume", st.stdout)
        self.assertIn("UNTRACKED fixed     /Library/UnexpectedFixed", st.stdout)
        self.assertIn("UNTRACKED sticky    ~/Documents/History", st.stdout)
        self.assertIn("UNTRACKED sticky    ~/Music/ritornel-library", st.stdout)
        self.assertNotIn("HTTPStorages", st.stdout)
        self.assertNotIn("OptGuide", st.stdout)
        self.assertNotIn("Chromium/Default/History", st.stdout)
        self.assertNotIn("RustBuildCache/mbx", st.stdout)
        self.assertIn("3 OS/app-managed sticky exclusions hidden", st.stdout)

        # --all-untracked reveals the filtered OS/app paths.
        st_all = self.run_cli("status", "--all-untracked", env=env)
        self.assertIn("HTTPStorages", st_all.stdout)
        self.assertIn("OptGuide", st_all.stdout)

        # 2. Non-interactive `apply` applies sticky without sudo and prints sudo commands.
        ap = self.run_cli("apply", env=env)
        self.assertEqual(ap.returncode, 0, ap.stderr)
        self.assertIn("excluded (sticky):", ap.stdout)
        self.assertIn("sudo tmutil addexclusion -p", ap.stderr)
        self.assertIn("statev2.sqlite-wal", ap.stderr)
        self.assertIn("sudo tmutil addexclusion -v", ap.stderr)
        calls = [json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()]
        self.assertFalse(any(c["cmd"] == "sudo" for c in calls))

        # 3. `apply --sudo` executes the privileged commands; subsequent status is 0 MISSING.
        calls_file.write_text("", encoding="utf-8")
        ap_sudo = self.run_cli("apply", "--sudo", env=env)
        self.assertEqual(ap_sudo.returncode, 0, ap_sudo.stderr)
        all_calls = [json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()]
        priv_tmutil = [
            c["args"]
            for c in all_calls
            if c["cmd"] == "tmutil" and c["args"][:2] in (["addexclusion", "-p"], ["addexclusion", "-v"])
        ]
        self.assertEqual(len(priv_tmutil), 2)
        self.assertEqual(priv_tmutil[0][:2], ["addexclusion", "-p"])
        self.assertEqual(len(priv_tmutil[0][2:]), 3)  # db + -wal + -shm
        self.assertEqual(priv_tmutil[1][:2], ["addexclusion", "-v"])
        if not (hasattr(os, "geteuid") and os.geteuid() == 0):
            sudo_calls = [c for c in all_calls if c["cmd"] == "sudo"]
            self.assertEqual(len(sudo_calls), 2)

        st_after = self.run_cli("status", env=env)
        self.assertEqual(st_after.returncode, 0, st_after.stdout + st_after.stderr)
        self.assertIn("Summary: 3 OK, 0 MISSING, 1 ABSENT", st_after.stdout)

    def test_audit_parses_runs_jumps_and_large_files(self):
        env, _, _, _ = self.make_stubs()
        sample_log = self.base / "backupd.log"
        sample_log.write_text(
            "2026-12-13 15:53:06.297 I  backupd[511:1] [com.apple.TimeMachine:CopyProgress] .•• .\n"
            "\tCopied: 2821 (l:599.7 MB p:622.1 MB) Propagated: 100 (l:1 GB p:1 GB)\n"
            "\tCurrent: 10 MB/(l:10 MB,p:10 MB) - /Volumes/Backups of Hyperion/2026-12-13-152834.inprogress/Data/Users/kelchm/small.txt\n"
            "2026-12-13 15:54:07.687 I  backupd[511:1] [com.apple.TimeMachine:CopyProgress] .•• .\n"
            f"\tCopied: 4346 (l:2.27 GB p:2.3 GB) Propagated: 200 (l:1 GB p:1 GB)\n"
            f"\tCurrent: 100.7 MB/(l:389.5 MB,p:389.5 MB) - /Volumes/Backups of Hyperion/2026-12-13-152834.inprogress/Data{self.home}/.t3/userdata/statev2.sqlite\n"
            "2026-12-13 16:25:57.774 I  backupd[511:1] [com.apple.TimeMachine:CopyProgress] Finished copying from volume \"Data\"\n"
            "\t       11784 Total Items Added (l: 4.62 GB p: 4.71 GB)\n"
            "\t        5684 Files Copied (l: 1.31 GB p: 1.34 GB)\n"
            "\t          80 Files Delta Copied (l: 3.31 GB p: 3.36 GB)\n"
            "2026-12-13 17:43:45.000 I  backupd[511:1] [com.apple.TimeMachine:BackupCopier]\n"
            "\t       5000 Total Items Added (l: 8.0 GB p: 8.76 GB)\n"
            "\t       4000 Files Copied (l: 7.0 GB p: 7.37 GB)\n"
            "\t         16 Files Delta Copied (l: 200 MB p: 228 MB)\n"
            "2026-12-13 17:43:45.824 E  backupd[511:1] [com.apple.TimeMachine:BackupCopier] Copy stage cancelled\n",
            encoding="utf-8",
        )
        res = self.run_cli("audit", "--log-file", str(sample_log), "--min-mb", "100", env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("2026-12-13 16:25:57  OK", res.stdout)
        self.assertIn("2026-12-13 17:43:45  CANCELED", res.stdout)
        self.assertIn("+   1.7 GB", res.stdout)
        self.assertIn("389.5 MB  ( 1 ticks, 1 run(s))  ~/.t3/userdata/statev2.sqlite [manifest]", res.stdout)

        # A <50 MB pass summary must still reset progress counters so the next pass
        # does not produce a spurious cross-pass byte jump.
        cross_pass_log = self.base / "cross-pass.log"
        cross_pass_log.write_text(
            "2026-12-13 10:00:00.000 I  backupd[1:1] [com.apple.TimeMachine:CopyProgress]\n"
            "\tCopied: 10 (l:20 MB p:20 MB) Propagated: 0 (l:0 B p:0 B)\n"
            "2026-12-13 10:01:00.000 I  backupd[1:1] [com.apple.TimeMachine:CopyProgress]\n"
            "\t          10 Total Items Added (l: 20 MB p: 20 MB)\n"
            "2026-12-13 11:00:00.000 I  backupd[1:1] [com.apple.TimeMachine:CopyProgress]\n"
            "\tCopied: 200 (l:150 MB p:150 MB) Propagated: 0 (l:0 B p:0 B)\n",
            encoding="utf-8",
        )
        cp_res = self.run_cli("audit", "--log-file", str(cross_pass_log), "--min-mb", "50", env=env)
        self.assertEqual(cp_res.returncode, 0, cp_res.stderr)
        self.assertIn("Largest byte jumps", cp_res.stdout)
        self.assertNotIn("+  130.0 MB", cp_res.stdout)

        # Non-finite and negative --min-mb values are rejected cleanly with exit 2.
        for bad_mb in ("nan", "inf", "-5"):
            bad_res = self.run_cli("audit", "--log-file", str(sample_log), "--min-mb", bad_mb, env=env)
            self.assertEqual(bad_res.returncode, 2)
            self.assertIn("finite non-negative", bad_res.stderr)

    def test_sizes_and_add_subcommands(self):
        env, _, _, _ = self.make_stubs()
        cache = self.home / ".cache"
        cache.mkdir()
        (cache / "blob.bin").write_bytes(b"x" * 16384)

        sz = self.run_cli("sizes", env=env)
        self.assertEqual(sz.returncode, 0, sz.stderr)
        self.assertIn("[caches]", sz.stdout)
        self.assertIn("~/.cache", sz.stdout)
        self.assertIn("ABSENT  ~/.absent-cache", sz.stdout)

        # Add a new documented entry directly to our test manifest.
        added = self.run_cli(
            "--config",
            str(self.manifest),
            "add",
            "~/Library/pnpm",
            "--category",
            "caches",
            "--mode",
            "sticky",
            "--reason",
            "Global pnpm store",
            "--backup",
            "reproducible",
            "--added",
            "2026-12-13",
            env=env,
        )
        self.assertEqual(added.returncode, 0, added.stderr)
        entries = TM.load_manifest(self.manifest, host="hyperion", home=str(self.home))
        self.assertIn("~/Library/pnpm", {e.raw_path for e in entries})

        # Duplicate add fails cleanly with exit 2.
        dup = self.run_cli(
            "--config",
            str(self.manifest),
            "add",
            "~/Library/pnpm",
            "--category",
            "caches",
            "--mode",
            "sticky",
            "--reason",
            "Duplicate",
            env=env,
        )
        self.assertEqual(dup.returncode, 2)
        self.assertIn("duplicate", dup.stderr)

    def test_add_validates_in_memory_contracts_home_and_escapes_control_chars(self):
        env, _, _, _ = self.make_stubs()
        before = self.manifest.read_text(encoding="utf-8")

        # Cross-host duplicate, bad category names, and bad host names must all fail
        # without modifying the manifest on disk.
        bad_invocations = [
            (["add", "/opt/other-only", "--category", "caches", "--mode", "fixed", "--reason", "cross-host dup"], "duplicate fixed exclusion"),
            (["add", "~/foo", "--category", "hosts", "--mode", "sticky", "--reason", "reserved"], "cannot be 'hosts'"),
            (["add", "~/foo", "--category", "my cat", "--mode", "sticky", "--reason", "space"], "invalid --category"),
            (["add", "~/foo", "--category", "a.b", "--mode", "sticky", "--reason", "dot"], "invalid --category"),
            (["add", "~/foo", "--host-section", "bad host", "--mode", "sticky", "--reason", "space"], "invalid --host-section"),
        ]
        for cli_args, expected_err in bad_invocations:
            with self.subTest(cli_args=cli_args):
                res = self.run_cli("--config", str(self.manifest), *cli_args, env=env)
                self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
                self.assertIn(expected_err, res.stderr)
                self.assertEqual(self.manifest.read_text(encoding="utf-8"), before)

        # Shell-expanded $HOME path is contracted to ~/ and control chars are TOML-escaped.
        expanded_path = str(self.home / "Library/Caches/Example")
        res_ok = self.run_cli(
            "--config",
            str(self.manifest),
            "add",
            expanded_path,
            "--category",
            "caches",
            "--mode",
            "sticky",
            "--reason",
            "Contains\ttab\rand\x07bell",
            env=env,
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
        after = self.manifest.read_text(encoding="utf-8")
        self.assertIn('path = "~/Library/Caches/Example"', after)
        self.assertNotIn(str(self.home), after)
        entries = TM.load_manifest(self.manifest, host="hyperion", home=str(self.home))
        added_entry = next(e for e in entries if e.raw_path == "~/Library/Caches/Example")
        self.assertEqual(added_entry.reason, "Contains\ttab\rand\x07bell")

        # Adding a path that exists on the active host (hyperion) into a different
        # host section (other) succeeds cleanly.
        cross_host_ok = self.run_cli(
            "--config",
            str(self.manifest),
            "add",
            str(self.base / "Volumes/RustBuildCache"),
            "--host-section",
            "other",
            "--mode",
            "volumes",
            "--reason",
            "Same volume path on another host",
            env=env,
        )
        self.assertEqual(cross_host_ok.returncode, 0, cross_host_ok.stderr)

        # Symlinked --config preserves the symlink and updates its target.
        link_manifest = self.base / "symlink-exclusions.toml"
        link_manifest.symlink_to(self.manifest)
        sym_res = self.run_cli(
            "--config",
            str(link_manifest),
            "add",
            "~/Library/Caches/ViaSymlink",
            "--category",
            "caches",
            "--mode",
            "sticky",
            "--reason",
            "Added via symlink",
            env=env,
        )
        self.assertEqual(sym_res.returncode, 0, sym_res.stderr)
        self.assertTrue(link_manifest.is_symlink())
        self.assertIn("~/Library/Caches/ViaSymlink", self.manifest.read_text(encoding="utf-8"))

    def test_non_dict_plist_nested_sizes_and_daily_backup_freshness(self):
        env, _, _, plist_file = self.make_stubs()

        # Non-dictionary Time Machine plist root falls back to unreadable without crashing.
        with plist_file.open("wb") as f:
            plistlib.dump(["not", "a", "dict"], f)
        raw, norm, uuids, readable = TM.read_tm_plist(plist_file)
        self.assertFalse(readable)
        self.assertEqual((raw, norm, uuids), ([], set(), set()))

        # Nested exclusions do not double-count in the grand total of `sizes`.
        nested_manifest = self.base / "nested.toml"
        nested_manifest.write_text(
            '[[caches.sticky]]\npath = "~/.cache"\nreason = "root"\n\n'
            '[[caches.sticky]]\npath = "~/.cache/sub"\nreason = "nested"\n',
            encoding="utf-8",
        )
        sub = self.home / ".cache/sub"
        sub.mkdir(parents=True)
        (sub / "blob.bin").write_bytes(b"z" * 102400)
        sz = self.run_cli("--config", str(nested_manifest), "sizes", env=env)
        self.assertEqual(sz.returncode, 0, sz.stderr)
        # Extract per-entry root size and grand total; grand total must equal root size (not 2x).
        lines = sz.stdout.splitlines()
        root_size = next(ln.split("~/.cache")[0].strip() for ln in lines if ln.endswith("~/.cache"))
        total_line = next(ln for ln in lines if ln.startswith("Total on-disk size"))
        self.assertTrue(total_line.endswith(root_size), f"{total_line!r} != root {root_size!r}")

        # Daily SQLite backup freshness in `status` + initial-archive guard in `apply --sudo`.
        db = self.home / ".t3/userdata/statev2.sqlite"
        db.parent.mkdir(parents=True)
        db.write_bytes(b"sqlite")
        backup_dir = self.home / "Backups/sqlite-daily"
        fresh_manifest = self.base / "fresh.toml"
        fresh_manifest.write_text(
            '[[live_databases.fixed]]\n'
            'path = "~/.t3/userdata/statev2.sqlite"\n'
            'wal = true\n'
            'backup_prefix = "t3-statev2"\n'
            'reason = "Live DB"\n',
            encoding="utf-8",
        )
        with plist_file.open("wb") as f:
            plistlib.dump({"SkipPaths": [], "ExcludedVolumeUUIDs": []}, f)
        env_b = dict(env, TM_EXCLUSIONS_CONFIG=str(fresh_manifest), SQLITE_BACKUP_DIR=str(backup_dir))

        # 1. No daily archive yet -> apply --sudo refuses -p unless --force is passed.
        blocked = self.run_cli("apply", "--sudo", env=env_b)
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("refusing to add fixed-path (-p)", blocked.stderr)

        # 2. Fresh archive (<48h) -> apply --sudo succeeds, then status returns 0.
        backup_dir.mkdir(parents=True)
        archive = backup_dir / "t3-statev2-2026-12-13.sqlite.zst"
        archive.write_bytes(b"zst-data")
        ok_apply = self.run_cli("apply", "--sudo", env=env_b)
        self.assertEqual(ok_apply.returncode, 0, ok_apply.stderr)
        st_fresh = self.run_cli("status", env=env_b)
        self.assertEqual(st_fresh.returncode, 0, st_fresh.stdout + st_fresh.stderr)
        self.assertIn("[daily sqlite backups]", st_fresh.stdout)
        self.assertIn("OK      t3-statev2", st_fresh.stdout)

        # 3. Stale archive (>48h) -> status warns STALE and returns exit 1 even when SkipPaths is OK.
        old_ts = time.time() - 72 * 3600
        os.utime(archive, (old_ts, old_ts))
        st_stale = self.run_cli("status", env=env_b)
        self.assertEqual(st_stale.returncode, 1)
        self.assertIn("STALE   t3-statev2", st_stale.stdout)
        self.assertIn("1 backup alert(s)", st_stale.stdout)

    def test_sizes_partial_du_and_apply_unreadable_plist_warning(self):
        env, _, _, plist_file = self.make_stubs()
        cache = self.home / ".cache"
        cache.mkdir()
        stub_bin = Path(env["PATH"].split(":")[0])
        (stub_bin / "du").write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "print(f'1024\\t{sys.argv[2]}')\n"
            "print('du: permission denied on subdir', file=sys.stderr)\n"
            "raise SystemExit(1)\n",
            encoding="utf-8",
        )
        (stub_bin / "du").chmod(0o755)
        sz = self.run_cli("sizes", env=env)
        self.assertEqual(sz.returncode, 0, sz.stderr)
        self.assertIn("1.0 MB  ~/.cache  (partial: du: permission denied on subdir)", sz.stdout)
        self.assertNotIn("ERR", sz.stdout)

        # Unreadable plist warns in apply just like status.
        plist_file.unlink()
        ap = self.run_cli("apply", "--dry-run", env=env)
        self.assertEqual(ap.returncode, 0, ap.stderr)
        self.assertIn("could not read", ap.stderr)

    def test_tcc_denied_fixed_path_uses_skip_paths_without_crashing_or_marking_absent(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("chmod 000 does not enforce EACCES as root")

        tcc_manifest = self.base / "tcc-exclusions.toml"
        tcc_manifest.write_text(
            '[[caches.fixed]]\n'
            'path = "~/Library/Application Support/discord/Cache"\n'
            'reason = "Discord TCC-protected cache"\n\n'
            '[[caches.fixed]]\n'
            'path = "~/Library/Application Support/not-installed/Cache"\n'
            'reason = "Absent app cache"\n',
            encoding="utf-8",
        )
        discord_dir = self.home / "Library/Application Support/discord"
        discord_cache = discord_dir / "Cache"
        discord_cache.mkdir(parents=True)
        discord_dir.chmod(0o000)
        self.addCleanup(lambda: discord_dir.chmod(0o700) if discord_dir.exists() else None)

        env, _, _, plist_file = self.make_stubs()
        env["TM_EXCLUSIONS_CONFIG"] = str(tcc_manifest)
        # Simulate non-FDA tmutil failing with Operation not permitted on TCC paths.
        stub_bin = Path(env["PATH"].split(":")[0])
        (stub_bin / "tmutil").write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "if sys.argv[1:2] == ['isexcluded']:\n"
            "    print('Operation not permitted', file=sys.stderr)\n"
            "    raise SystemExit(1)\n"
            "raise SystemExit(0)\n",
            encoding="utf-8",
        )
        (stub_bin / "tmutil").chmod(0o755)

        # 1. Not yet in SkipPaths -> MISSING (not ABSENT), apply prints sudo -p command, sizes shows DENIED.
        st_missing = self.run_cli("status", env=env)
        self.assertEqual(st_missing.returncode, 1)
        self.assertIn("MISSING fixed     ~/Library/Application Support/discord/Cache", st_missing.stdout)
        self.assertIn("ABSENT  fixed     ~/Library/Application Support/not-installed/Cache", st_missing.stdout)

        ap_missing = self.run_cli("apply", env=env)
        self.assertEqual(ap_missing.returncode, 0)
        self.assertIn("sudo tmutil addexclusion -p", ap_missing.stderr)
        self.assertIn("discord/Cache", ap_missing.stderr)

        sz = self.run_cli("sizes", env=env)
        self.assertEqual(sz.returncode, 0, sz.stderr)
        self.assertIn("DENIED  ~/Library/Application Support/discord/Cache", sz.stdout)
        self.assertIn("ABSENT  ~/Library/Application Support/not-installed/Cache", sz.stdout)

        # 2. Present in SkipPaths -> OK directly from SkipPaths even when stat + tmutil isexcluded are denied.
        with plist_file.open("wb") as f:
            plistlib.dump({"SkipPaths": [str(discord_cache)], "ExcludedVolumeUUIDs": []}, f)
        st_ok = self.run_cli("status", env=env)
        self.assertEqual(st_ok.returncode, 0, st_ok.stdout + st_ok.stderr)
        self.assertIn("OK      fixed     ~/Library/Application Support/discord/Cache", st_ok.stdout)
        ap_ok = self.run_cli("apply", env=env)
        self.assertEqual(ap_ok.returncode, 0, ap_ok.stderr)
        self.assertIn("All active Time Machine exclusions are configured.", ap_ok.stdout)


@unittest.skipIf(os.name == "nt", "macOS backup scripts require POSIX bash")
class BackupSqliteDbsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.backup_dir = self.home / "Backups/sqlite-daily"

    def make_wal_db(self, rel_path, rows):
        db_path = self.home / rel_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(db_path))
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
        con.executemany("INSERT INTO notes (body) VALUES (?)", [(r,) for r in rows])
        con.commit()
        return con, db_path

    def run_backup(self, *, extra_env=None, stub_tmutil=False):
        env = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "SQLITE_BACKUP_HOME": str(self.home),
            "SQLITE_BACKUP_DIR": str(self.backup_dir),
            "SQLITE_BACKUP_DATE": "2026-12-12",
            "SQLITE_BACKUP_TIMEOUT_MS": "5000",
        }
        if stub_tmutil:
            stub_bin = self.base / "noop-tmutil-bin"
            stub_bin.mkdir(exist_ok=True)
            tmutil_stub = stub_bin / "tmutil"
            if not tmutil_stub.exists():
                tmutil_stub.write_text(
                    "#!/bin/sh\n"
                    'if [ "$1" = "isexcluded" ]; then\n'
                    '  printf "[Excluded]  %s\\n" "$2"\n'
                    "fi\n"
                    "exit 0\n",
                    encoding="utf-8",
                )
                tmutil_stub.chmod(0o755)
            env["PATH"] = f"{stub_bin}{os.pathsep}{env['PATH']}"
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [BASH, str(BACKUP_SCRIPT)],
            env=env,
            text=True,
            capture_output=True,
        )

    def test_script_passes_bash_syntax_check(self):
        res = subprocess.run([BASH, "-n", str(BACKUP_SCRIPT)], text=True, capture_output=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_missing_zstd_errors_clearly(self):
        stub_bin = self.base / "no-zstd-bin"
        stub_bin.mkdir()
        for tool in ("date", "mkdir", "chmod", "mktemp", "rm", "mv", "uname"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, stub_bin / tool)
        fake_sqlite = stub_bin / "sqlite3"
        fake_sqlite.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_sqlite.chmod(0o755)
        res = self.run_backup(extra_env={"PATH": str(stub_bin), "SQLITE_BACKUP_EXTRA_PATH": ""})
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("zstd not found", res.stderr)

    def test_online_and_closed_wal_backup_round_trip_permissions_and_cleanup(self):
        if not (shutil.which("sqlite3") and shutil.which("zstd")):
            self.skipTest("sqlite3 and zstd CLIs are required")

        t3_con, _ = self.make_wal_db(".t3/userdata/statev2.sqlite", ["alpha", "beta"])
        self.addCleanup(t3_con.close)
        oc_con, oc_path = self.make_wal_db(".local/share/opencode/opencode.db", ["gamma"])
        oc_con.close()
        self.assertFalse(Path(f"{oc_path}-wal").exists())

        res = self.run_backup()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.backup_dir.stat().st_mode & 0o777, 0o700)

        t3_archive = self.backup_dir / "t3-statev2-2026-12-12.sqlite.zst"
        oc_archive = self.backup_dir / "opencode-2026-12-12.sqlite.zst"
        self.assertEqual(t3_archive.stat().st_mode & 0o777, 0o600)
        self.assertEqual(oc_archive.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            sorted(p.name for p in self.backup_dir.iterdir()),
            ["opencode-2026-12-12.sqlite.zst", "t3-statev2-2026-12-12.sqlite.zst"],
        )

        for archive, expected in ((t3_archive, ["alpha", "beta"]), (oc_archive, ["gamma"])):
            restored = self.base / f"{archive.stem}.restored"
            dec = subprocess.run(["zstd", "-d", "-f", "-q", str(archive), "-o", str(restored)], text=True, capture_output=True)
            self.assertEqual(dec.returncode, 0, dec.stderr)
            rcon = sqlite3.connect(str(restored))
            try:
                self.assertEqual(rcon.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertEqual([r[0] for r in rcon.execute("SELECT body FROM notes ORDER BY id").fetchall()], expected)
            finally:
                rcon.close()

        if sys.platform == "darwin" and shutil.which("xattr"):
            xattr = subprocess.run(["xattr", str(t3_archive)], text=True, capture_output=True)
            self.assertNotIn("com_apple_backup_excludeItem", xattr.stdout)

    def test_retention_keeps_last_seven_daily_archives_per_db(self):
        if not (shutil.which("sqlite3") and shutil.which("zstd")):
            self.skipTest("sqlite3 and zstd CLIs are required")

        t3_con, _ = self.make_wal_db(".t3/userdata/statev2.sqlite", ["row1"])
        self.addCleanup(t3_con.close)
        self.backup_dir.mkdir(parents=True)
        for day in range(1, 10):
            (self.backup_dir / f"t3-statev2-2026-12-0{day}.sqlite.zst").write_bytes(b"old")
        unrelated = self.backup_dir / "README.txt"
        unrelated.write_text("keep\n", encoding="utf-8")

        res = self.run_backup(extra_env={"SQLITE_BACKUP_DATE": "2026-12-10"}, stub_tmutil=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            sorted(p.name for p in self.backup_dir.glob("t3-statev2-*.sqlite.zst")),
            [f"t3-statev2-2026-12-{day:02d}.sqlite.zst" for day in range(4, 11)],
        )
        self.assertTrue(unrelated.is_file())

    def test_corrupt_empty_and_staging_failures_preserve_existing_backups(self):
        if not (shutil.which("sqlite3") and shutil.which("zstd")):
            self.skipTest("sqlite3 and zstd CLIs are required")

        # 1. Corrupt internal B-tree page (t3) + empty source (codex) + healthy DB (opencode).
        bad_path = self.home / ".t3/userdata/statev2.sqlite"
        bad_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(bad_path))
        con.execute("CREATE TABLE items (body TEXT)")
        con.executemany("INSERT INTO items VALUES (?)", [(f"p-{i}-" + "x" * 300,) for i in range(60)])
        con.commit()
        con.close()
        raw = bytearray(bad_path.read_bytes())
        for i in range(4096, 4200):
            raw[i] ^= 0xFF
        bad_path.write_bytes(raw)

        empty_codex = self.home / ".codex/thread_history_1.sqlite"
        empty_codex.parent.mkdir(parents=True, exist_ok=True)
        empty_codex.write_bytes(b"")

        oc_con, _ = self.make_wal_db(".local/share/opencode/opencode.db", ["healthy"])
        self.addCleanup(oc_con.close)

        self.backup_dir.mkdir(parents=True)
        seeded = [f"t3-statev2-2026-12-{day:02d}.sqlite.zst" for day in range(1, 9)]
        for name in seeded:
            (self.backup_dir / name).write_bytes(b"prior")

        res = self.run_backup(extra_env={"SQLITE_BACKUP_DATE": "2026-12-10"}, stub_tmutil=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("PRAGMA quick_check", res.stderr)
        self.assertIn("source database", res.stderr)
        self.assertTrue((self.backup_dir / "opencode-2026-12-10.sqlite.zst").is_file())
        self.assertEqual(sorted(p.name for p in self.backup_dir.glob("t3-statev2-*.sqlite.zst")), seeded)
        self.assertEqual([p for p in self.backup_dir.iterdir() if p.name.startswith(".tmp.")], [])

        # 1b. Database with only internal sqlite_sequence table (no user tables) is rejected.
        seq_only_path = self.home / ".codex/thread_history_1.sqlite"
        seq_only_path.parent.mkdir(parents=True, exist_ok=True)
        scon = sqlite3.connect(str(seq_only_path))
        scon.execute("CREATE TABLE gone (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        scon.execute("DROP TABLE gone")
        scon.commit()
        scon.close()
        res_seq = self.run_backup(extra_env={"SQLITE_BACKUP_DATE": "2026-12-11"}, stub_tmutil=True)
        self.assertNotEqual(res_seq.returncode, 0)
        self.assertIn("contains no user tables", res_seq.stderr)
        self.assertFalse((self.backup_dir / "codex-thread-history-1-2026-12-11.sqlite.zst").exists())

        # 2. Failed staging exclusion aborts cleanly before running sqlite3.
        fail_bin = self.base / "fail-tmutil-bin"
        fail_bin.mkdir()
        (fail_bin / "tmutil").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (fail_bin / "tmutil").chmod(0o755)
        res2 = self.run_backup(
            extra_env={
                "PATH": f"{fail_bin}{os.pathsep}{os.environ['PATH']}",
                "SQLITE_BACKUP_REQUIRE_TM_EXCLUSION": "1",
            }
        )
        self.assertNotEqual(res2.returncode, 0)
        self.assertIn("failed to exclude staging directory", res2.stderr)
        self.assertEqual([p for p in self.backup_dir.iterdir() if p.name.startswith(".tmp.")], [])

    def test_concurrent_wal_writer_does_not_livelock_backup(self):
        if not (shutil.which("sqlite3") and shutil.which("zstd")):
            self.skipTest("sqlite3 and zstd CLIs are required")

        db_path = self.home / ".t3/userdata/statev2.sqlite"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(db_path))
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, pad BLOB)")
        # ~20 MB DB so .backup crosses many 100-page steps.
        blob = b"a" * 4000
        con.executemany("INSERT INTO items (pad) VALUES (?)", [(blob,) for _ in range(5000)])
        con.commit()
        con.close()

        stop = threading.Event()
        writer_errors = []

        def writer():
            w = sqlite3.connect(str(db_path), timeout=30.0)
            try:
                while not stop.is_set():
                    w.execute("INSERT INTO items (pad) VALUES (?)", (b"w" * 200,))
                    w.commit()
                    time.sleep(0.002)
            except Exception as exc:
                writer_errors.append(exc)
            finally:
                w.close()

        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        try:
            time.sleep(0.03)
            env = {
                "HOME": str(self.home),
                "PATH": os.environ["PATH"],
                "SQLITE_BACKUP_HOME": str(self.home),
                "SQLITE_BACKUP_DIR": str(self.backup_dir),
                "SQLITE_BACKUP_DATE": "2026-12-12",
                "SQLITE_BACKUP_TIMEOUT_MS": "5000",
            }
            res = subprocess.run(
                [BASH, str(BACKUP_SCRIPT)],
                env=env,
                text=True,
                capture_output=True,
                timeout=15,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
        finally:
            stop.set()
            thread.join(timeout=5)

        self.assertEqual(writer_errors, [])
        archive = self.backup_dir / "t3-statev2-2026-12-12.sqlite.zst"
        self.assertTrue(archive.is_file())
        restored = self.base / "concurrent.restored.sqlite"
        dec = subprocess.run(["zstd", "-d", "-f", "-q", str(archive), "-o", str(restored)], text=True, capture_output=True)
        self.assertEqual(dec.returncode, 0, dec.stderr)
        rcon = sqlite3.connect(str(restored))
        try:
            self.assertEqual(rcon.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertGreaterEqual(rcon.execute("SELECT COUNT(*) FROM items").fetchone()[0], 5000)
        finally:
            rcon.close()

    def test_lock_blocks_overlap_and_sweeps_stale_lock_and_tmp_dirs(self):
        if not (shutil.which("sqlite3") and shutil.which("zstd")):
            self.skipTest("sqlite3 and zstd CLIs are required")

        self.backup_dir.mkdir(parents=True)
        stale_tmp = self.backup_dir / ".tmp.orphaned"
        stale_tmp.mkdir()
        (stale_tmp / "leftover.sqlite").write_bytes(b"junk")

        # Live backup-sqlite-dbs process PID must abort without removing .tmp dirs.
        fake_holder = self.base / "backup-sqlite-dbs.sh"
        fake_holder.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
        fake_holder.chmod(0o755)
        holder = subprocess.Popen([BASH, str(fake_holder)])
        self.addCleanup(lambda: (holder.terminate(), holder.wait(timeout=5)) if holder.poll() is None else None)
        lock_dir = self.backup_dir / ".lock"
        lock_dir.mkdir()
        (lock_dir / "pid").write_text(f"{holder.pid}\n", encoding="utf-8")
        res_locked = self.run_backup(stub_tmutil=True)
        self.assertNotEqual(res_locked.returncode, 0)
        self.assertIn("already running", res_locked.stderr)
        self.assertTrue(stale_tmp.is_dir())
        holder.terminate()
        holder.wait(timeout=5)

        # Recycled live non-backup PID (current python unittest process) is reclaimed as stale.
        (lock_dir / "pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        res_reclaimed = self.run_backup(stub_tmutil=True)
        self.assertEqual(res_reclaimed.returncode, 0, res_reclaimed.stderr)
        self.assertFalse(stale_tmp.exists())
        self.assertFalse(lock_dir.exists())

        # Dead PID is also reclaimed cleanly.
        stale_tmp.mkdir()
        lock_dir.mkdir()
        (lock_dir / "pid").write_text("99999999\n", encoding="utf-8")
        res_dead = self.run_backup(stub_tmutil=True)
        self.assertEqual(res_dead.returncode, 0, res_dead.stderr)
        self.assertFalse(stale_tmp.exists())
        self.assertFalse(lock_dir.exists())


@unittest.skipIf(os.name == "nt", "macOS bootstrap scripts require POSIX bash")
class BootstrapHooksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CHEZMOI:
            raise RuntimeError("chezmoi is required; install it or set CHEZMOI to its executable")
        cls.cache = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.cache.cleanup)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.config = self.base / "chezmoi.toml"
        data = dict(
            profile="standalone",
            name="Test User",
            email="test@example.com",
            signingMethod="none",
            signingKey="",
            sshAgent="system",
            bootstrap=True,
        )
        text = "[data]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in data.items())
        text += "[data.modules]\n" + "".join(f"{k} = {str(v).lower()}\n" for k, v in DEFAULTS["standalone"].items())
        self.config.write_text(text, encoding="utf-8")

    def chezmoi(self, *args):
        override = json.dumps({"chezmoi": {"os": "darwin", "arch": "arm64"}})
        res = subprocess.run(
            [
                CHEZMOI, "-S", str(ROOT), "-D", str(self.home), "-c", str(self.config),
                "--persistent-state", str(self.base / "state.boltdb"),
                "--cache", self.cache.name, "--no-tty", "--override-data", override, *args,
            ],
            text=True, capture_output=True,
        )
        if res.returncode != 0:
            self.fail(f"chezmoi {' '.join(args)} failed:\n{res.stderr}\n{res.stdout}")
        return res

    def test_bootstrap_09_and_10_execution_and_alternate_dest_guard(self):
        self.chezmoi("apply", "--exclude", "scripts", "--force")
        rendered_09 = self.chezmoi("execute-template", "-f", str(SCRIPT_09)).stdout
        rendered_10 = self.chezmoi("execute-template", "-f", str(SCRIPT_10)).stdout

        plist = self.home / "Library/LaunchAgents/io.kelch.sqlite-daily-backup.plist"
        parsed = plistlib.loads(plist.read_bytes())
        self.assertEqual(parsed["Label"], "io.kelch.sqlite-daily-backup")
        self.assertEqual(parsed["StartCalendarInterval"], {"Hour": 3, "Minute": 30})
        self.assertEqual(parsed["ProgramArguments"], [f"{self.home}/.local/bin/backup-sqlite-dbs.sh"])

        # Stub launchctl + tmutil + isolated PATH using sys.executable (never a mise shim).
        bins = self.base / "hook-bin"
        bins.mkdir()
        os.symlink(sys.executable, bins / "python3")
        for tool in ("id", "mkdir", "sleep", "plutil"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, bins / tool)

        lc_state = self.base / "lc-state.json"
        lc_calls = self.base / "lc-calls.jsonl"
        lc_state.write_text(json.dumps({"loaded": False}), encoding="utf-8")
        (bins / "launchctl").write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "args = sys.argv[1:]\n"
            "open(os.environ['LC_CALLS'], 'a').write(json.dumps(args) + '\\n')\n"
            "st = json.loads(open(os.environ['LC_STATE']).read())\n"
            "if args[:1] == ['print']:\n"
            "    if args[1].count('/') == 1: raise SystemExit(113 if os.environ.get('LC_HEADLESS') == '1' else 0)\n"
            "    raise SystemExit(0 if st['loaded'] else 113)\n"
            "if args[:1] == ['bootout']:\n"
            "    if os.environ.get('LC_STUCK_BOOTOUT') != '1': st['loaded'] = False\n"
            "elif args[:1] == ['bootstrap']: st['loaded'] = True\n"
            "elif args[:1] != ['enable']: raise SystemExit(2)\n"
            "open(os.environ['LC_STATE'], 'w').write(json.dumps(st))\n",
            encoding="utf-8",
        )
        (bins / "launchctl").chmod(0o755)
        zstd_stub = bins / "zstd"
        zstd_stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        zstd_stub.chmod(0o755)

        env09 = {
            "HOME": str(self.home),
            "PATH": str(bins),
            "LC_STATE": str(lc_state),
            "LC_CALLS": str(lc_calls),
            "SQLITE_BACKUP_EXTRA_PATH": "",
        }

        # Hook 09: first load, idempotent reload, headless skip, missing-zstd warning.
        r1 = subprocess.run([BASH], input=rendered_09, text=True, capture_output=True, env=env09)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r1.stderr, "")

        lc_calls.write_text("", encoding="utf-8")
        r2 = subprocess.run([BASH], input=rendered_09, text=True, capture_output=True, env=env09)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        verbs = [json.loads(l)[0] for l in lc_calls.read_text(encoding="utf-8").splitlines()]
        self.assertLess(verbs.index("bootout"), verbs.index("bootstrap"))

        r3 = subprocess.run([BASH], input=rendered_09, text=True, capture_output=True, env=dict(env09, LC_HEADLESS="1"))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("is not active", r3.stderr)

        zstd_stub.unlink()
        r4 = subprocess.run([BASH], input=rendered_09, text=True, capture_output=True, env=env09)
        self.assertEqual(r4.returncode, 0, r4.stderr)
        self.assertIn("zstd not found", r4.stderr)

        # Stuck bootout exits non-zero so chezmoi does not mark run_onchange done while unloaded.
        r5 = subprocess.run(
            [BASH],
            input=rendered_09,
            text=True,
            capture_output=True,
            env=dict(env09, LC_STUCK_BOOTOUT="1", SQLITE_BACKUP_BOOTOUT_WAIT_TENTHS="2"),
        )
        self.assertNotEqual(r5.returncode, 0)
        self.assertIn("did not finish tearing down", r5.stderr)

        # Hook 10: runs tm-exclusions apply non-interactively and exits 0.
        tm_calls = self.base / "tm10-calls.jsonl"
        (bins / "tmutil").write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "open(os.environ['TM10_CALLS'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1:2] == ['isexcluded']: print(f'[Included]  {sys.argv[2]}')\n",
            encoding="utf-8",
        )
        (bins / "tmutil").chmod(0o755)
        (self.home / ".cache").mkdir()
        (self.home / ".t3/userdata").mkdir(parents=True)
        (self.home / ".t3/userdata/statev2.sqlite").write_bytes(b"db")
        empty_plist = self.base / "empty-tm.plist"
        with empty_plist.open("wb") as f:
            plistlib.dump({"SkipPaths": [], "ExcludedVolumeUUIDs": []}, f)
        env10 = {
            "HOME": str(self.home),
            "PATH": f"{bins}:/usr/bin:/bin",
            "TM_EXCLUSIONS_HOST": "other-mac",
            "TM_PREFS_PLIST": str(empty_plist),
            "TM10_CALLS": str(tm_calls),
        }
        r10 = subprocess.run([BASH], input=rendered_10, text=True, capture_output=True, env=env10)
        self.assertEqual(r10.returncode, 0, r10.stderr)
        self.assertIn("excluded (sticky):", r10.stdout)
        self.assertIn("sudo tmutil addexclusion -p", r10.stderr)

        # Hook 10 warns cleanly without invoking tmutil when Python 3.11+ is unavailable.
        old_py_bin = self.base / "old-py-bin"
        old_py_bin.mkdir()
        (old_py_bin / "python3").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (old_py_bin / "python3").chmod(0o755)
        tm_calls.write_text("", encoding="utf-8")
        r10_nopy = subprocess.run(
            [BASH],
            input=rendered_10,
            text=True,
            capture_output=True,
            env=dict(env10, PATH=str(old_py_bin), TM_EXCLUSIONS_EXTRA_PATH=""),
        )
        self.assertEqual(r10_nopy.returncode, 0)
        self.assertIn("requires Python 3.11+", r10_nopy.stderr)
        self.assertEqual(tm_calls.read_text(encoding="utf-8"), "")

        # Alternate destination guard skips both hooks cleanly without invoking launchctl or tmutil.
        other_home = self.base / "real-home"
        other_home.mkdir()
        lc_calls.write_text("", encoding="utf-8")
        tm_calls.write_text("", encoding="utf-8")
        alt09 = subprocess.run([BASH], input=rendered_09, text=True, capture_output=True, env=dict(env09, HOME=str(other_home)))
        alt10 = subprocess.run([BASH], input=rendered_10, text=True, capture_output=True, env=dict(env10, HOME=str(other_home)))
        self.assertEqual(alt09.returncode, 0)
        self.assertIn("alternate destination", alt09.stderr)
        self.assertEqual(lc_calls.read_text(encoding="utf-8"), "")
        self.assertEqual(alt10.returncode, 0)
        self.assertIn("alternate destination", alt10.stderr)
        self.assertEqual(tm_calls.read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
