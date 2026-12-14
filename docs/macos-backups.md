# macOS Time Machine exclusions and daily SQLite backups

Hourly APFS Time Machine backups over SMB allocate fresh sparsebundle blocks for the full size of continuously written multi-GB SQLite databases and churn through large reproducible caches (`~/.cache`, `~/Library/pnpm`, `~/.t3/worktrees`, language toolchains, and Xcode caches).

On macOS (`tools` module), this repo manages:

1. **A declarative exclusion manifest** at `~/.config/timemachine/exclusions.toml` (`home/dot_config/timemachine/exclusions.toml`) with required `reason` metadata, optional `backup`/`added`/`notes` fields, `wal = true` sugar for SQLite databases, and per-host `[hosts.<lowercase-LocalHostName>]` sections.
2. **A zero-dependency Python 3.11+ CLI** at `~/.local/bin/tm-exclusions` (`status`, `list`, `apply`, `audit`, `sizes`, `add`), reconciled non-interactively by bootstrap step 10.
3. **A daily compressed SQLite backup LaunchAgent** (`~/Library/LaunchAgents/io.kelch.sqlite-daily-backup.plist`, loaded by bootstrap step 9) running `~/.local/bin/backup-sqlite-dbs.sh` at `03:30` local time.

## Manifest structure (`~/.config/timemachine/exclusions.toml`)

Entries are grouped by category (`[caches]`, `[agents]`, `[live_databases]`, and per-host `[hosts.<hostname>]`) and mode:

- **`sticky`**: unprivileged xattr (`tmutil addexclusion <path>`), applied automatically on existing paths during `chezmoi apply` / `tm-exclusions apply`.
- **`fixed`**: fixed-path rule in `/Library/Preferences/com.apple.TimeMachine.plist` (`sudo tmutil addexclusion -p <path>`). Required for live SQLite databases (where WAL/SHM recreation or `VACUUM` strips sticky xattrs), system paths under `/Library`, and TCC-protected app containers (such as Discord) where macOS App Data Protection blocks non-FDA sticky xattr updates. Setting `wal = true` expands `<path>` to `<path>`, `<path>-wal`, and `<path>-shm`.
- **`volumes`**: volume UUID rule (`sudo tmutil addexclusion -v /Volumes/<Name>`), tracked against `ExcludedVolumeUUIDs`.

`~/.t3/userdata/` itself is **not** excluded (settings, secrets, attachments, and providers remain backed up hourly), and `~/Backups/sqlite-daily/` stays `[Included]` so daily compressed SQLite archives are copied once per day and retained in weekly Time Machine snapshots.

## Setup on a macOS machine

1. Apply dotfiles (deploys `exclusions.toml`, `tm-exclusions`, `backup-sqlite-dbs.sh`, installs `zstd` via `Brewfile` when `packages = true`, loads the `03:30` LaunchAgent, applies unprivileged sticky exclusions, and prints any missing `sudo tmutil` commands non-blockingly):

   ```bash
   chezmoi diff
   chezmoi apply
   ```

2. Run and verify a manual SQLite backup **before** registering fixed-path exclusions for the live SQLite databases:

   ```bash
   ~/.local/bin/backup-sqlite-dbs.sh
   ls -lh ~/Backups/sqlite-daily/
   tmutil isexcluded ~/Backups/sqlite-daily/ ~/Backups/sqlite-daily/*.sqlite.zst
   ```

3. Apply missing privileged (`fixed` and `volumes`) exclusions:

   ```bash
   tm-exclusions apply --sudo
   ```

   macOS requires both `sudo` and **Full Disk Access** for the terminal app running `tmutil addexclusion -p` / `-v` (*System Settings -> Privacy & Security -> Full Disk Access*). To preview exact commands first, run `tm-exclusions apply --dry-run`. For live databases with `backup_prefix`, `apply --sudo` refuses to register `-p` rules until at least one daily archive exists in `~/Backups/sqlite-daily/` (pass `--force` to override).

4. Verify exclusions, daily SQLite backup freshness (<48 h), and LaunchAgent status:

   ```bash
   tm-exclusions status --verbose
   launchctl print "gui/$(id -u)/io.kelch.sqlite-daily-backup"
   ```

## Everyday `tm-exclusions` commands

```bash
tm-exclusions status                     # check declared exclusions + notable untracked ones
tm-exclusions status --verbose           # include backup/added/notes metadata
tm-exclusions status --all-untracked     # include OS/app-managed sticky xattrs too
tm-exclusions list [--verbose]           # print manifest entries grouped by category
tm-exclusions apply [--sudo] [--dry-run] # apply sticky rules; print or run sudo -p/-v rules
tm-exclusions audit [--last 24h] [--min-mb 50]  # rank recent backupd byte jumps & large files
tm-exclusions sizes                      # on-disk du -sh per category and entry
tm-exclusions add ~/path --category caches --mode sticky --reason "Why this is excluded"
```

Because bootstrap step 10 uses `run_onchange_`, sticky exclusions are re-applied automatically when `exclusions.toml` or `tm-exclusions` changes; if a cache directory is deleted and recreated later (for example `rm -rf ~/.cache`), rerun `tm-exclusions apply`.

## How daily SQLite backups work

`io.kelch.sqlite-daily-backup` is a per-user `LaunchAgent` in `gui/<uid>`, so scheduled backups run while your macOS user session is logged in (waking from sleep coalesces a missed `03:30` run). At `03:30` daily, `~/.local/bin/backup-sqlite-dbs.sh`:

1. Acquires a single-instance lock (`~/Backups/sqlite-daily/.lock`), sweeps any stale `.tmp.*` staging directories left behind by a prior killed run, checks each configured database (`~/.t3/userdata/statev2.sqlite`, `~/.codex/thread_history_1.sqlite`, `~/.local/share/opencode/opencode.db`), and skips absent ones cleanly.
2. Creates a private (`0700`), Time-Machine-excluded staging directory on the same filesystem as `~/Backups/sqlite-daily/` (refusing to stage uncompressed snapshots on macOS if the staging exclusion cannot be confirmed).
3. Pins a read snapshot (`BEGIN; SELECT count(*) FROM sqlite_master;`) so concurrent WAL writers cannot restart `.backup` between 100-page steps, takes an online consistent snapshot with `sqlite3 -batch -init /dev/null -bail "file:<src>?mode=rw" ".timeout 30000" "BEGIN; SELECT count(*) FROM sqlite_master;" ".backup 'snapshot.sqlite'" "COMMIT;"`, rejects zero-byte sources, and verifies `PRAGMA quick_check;` returns `ok` with at least one user table before compressing or replacing prior archives.
4. Compresses the snapshot with `zstd -T0 -3`, deletes the uncompressed snapshot immediately, sets mode `0600`, and atomically renames the archive to:
   - `~/Backups/sqlite-daily/t3-statev2-YYYY-MM-DD.sqlite.zst`
   - `~/Backups/sqlite-daily/codex-thread-history-1-YYYY-MM-DD.sqlite.zst`
   - `~/Backups/sqlite-daily/opencode-YYYY-MM-DD.sqlite.zst`
5. Retains the newest **7 daily** archives per database (only pruning a database's older backups after that day's verified archive is published).

Logs go to `~/Library/Logs/sqlite-daily-backup.log`. The LaunchAgent runs with `ProcessType = Background`, `LowPriorityIO = true`, and `LowPriorityBackgroundIO = true`.

## Restoring a `.sqlite.zst` backup

Before replacing a live SQLite database, **quit the owning application** and **remove any stale `-wal` and `-shm` sidecar files** so SQLite does not replay mismatched WAL pages over the restored snapshot. Stage the decompressed database in a private directory next to the target so permissions stay `0600`/`0700` and the final rename is atomic on the same filesystem.

Example restoring T3 Code's `statev2.sqlite` (run in `bash`, not `fish`):

```bash
# 1. Quit T3 Code completely and confirm no process holds the database open.
lsof ~/.t3/userdata/statev2.sqlite

# 2. Decompress into a private same-filesystem staging dir and require integrity_check == ok.
backup="$HOME/Backups/sqlite-daily/t3-statev2-YYYY-MM-DD.sqlite.zst"
(
  set -euo pipefail
  umask 077
  stage="$(mktemp -d "$HOME/.t3/userdata/.restore.XXXXXX")"
  trap 'rm -rf "$stage"' EXIT

  zstd -d "$backup" -o "$stage/statev2.sqlite"
  check="$(sqlite3 -batch -init /dev/null -bail "$stage/statev2.sqlite" 'PRAGMA integrity_check;')"
  if [ "$check" != "ok" ]; then
    echo "restore aborted: PRAGMA integrity_check failed: $check" >&2
    exit 1
  fi
  chmod 0600 "$stage/statev2.sqlite"

  # 3. Preserve the current database and sidecars before swapping in the verified snapshot.
  prev="$(mktemp -d "$HOME/.t3/userdata/statev2.pre-restore.$(date +%Y%m%dT%H%M%S).XXXXXX")"
  for f in "$HOME/.t3/userdata/statev2.sqlite" \
           "$HOME/.t3/userdata/statev2.sqlite-wal" \
           "$HOME/.t3/userdata/statev2.sqlite-shm"; do
    [ -e "$f" ] && mv "$f" "$prev/"
  done

  # 4. Atomically move the verified snapshot into place (rolling back from $prev if mv fails).
  if ! mv "$stage/statev2.sqlite" "$HOME/.t3/userdata/statev2.sqlite"; then
    for f in "$prev"/*; do
      [ -e "$f" ] && mv "$f" "$HOME/.t3/userdata/"
    done
    echo "restore failed; restored previous files from $prev" >&2
    exit 1
  fi
  echo "Restored statev2.sqlite (previous copy saved in $prev)"
)
```

If the restore is interrupted after step 3, move the saved files back out of `statev2.pre-restore.*` into `~/.t3/userdata/` before restarting T3 Code. For Codex (`~/.codex/thread_history_1.sqlite`) or OpenCode (`~/.local/share/opencode/opencode.db`), follow the same sequence with the matching archive prefix (`codex-thread-history-1-*` or `opencode-*`) and target directory.
