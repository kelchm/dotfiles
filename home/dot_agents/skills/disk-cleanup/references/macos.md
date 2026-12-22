# macOS (APFS)

APFS volumes in one container share its free space, and APFS clones share blocks between files. `du`, Finder's Get Info and most disk-map apps charge every clone its full size. Package managers clone on macOS (pnpm, bun and uv by default), and so do Finder copies, `cp -c` and Xcode simulators. A `node_modules` or virtualenv that `du` reports at several GB can therefore free almost nothing when deleted.

## 1. Find the volume

```sh
diskutil info "$target" | grep -E 'Container (Total|Free) Space|Volume Used Space|APFS Container'
diskutil apfs list            # every volume in the container and its usage
tmutil listlocalsnapshots /   # local snapshots
tmutil status                 # check Running = 1 (active Time Machine backup) up front
```

Pass a path on the volume you are cleaning (`/` for the startup disk). *Container Free Space* is the number cleanup changes. Finder's "available" figure includes purgeable data macOS can evict on its own, so it is not free space and not something cleanup frees. The space a snapshot retains is not reported by these commands. Use Disk Utility's snapshot list for it, and don't infer it from available minus free.

## 2. Rank directories

Prefer multi-threaded `dua aggregate -x -f binary --stats` over single-threaded `du -xk -d 1` on large APFS volumes (`du` can stall >60s on millions of entries, while `dua` scans concurrently and reports per-directory I/O error counts):

```sh
(cd /System/Volumes/Data && mise x aqua:Byron/dua-cli@3.0.3 -- dua aggregate -x -f binary --stats)
```

Avoid wrapping `dua` in a shell function (`dua() { ... }`), which breaks `xargs dua`; invoke `mise x ... -- dua` directly (or use a bash/zsh array `"${dua[@]}"`). `mise` shims (`dua`, `go`, `pnpm`) error when no global version is pinned, so invoke them through `mise x <tool> -- ...`. Fall back to `du` on small trees, when `mise` is unavailable, or if the volume has no headroom to fetch `dua`:

```sh
out=$(mktemp -d "${TMPDIR:-/tmp}/disk-audit.XXXXXX")
du -xk -d 1 /System/Volumes/Data 2> "$out/du-errors.log" | sort -nr | head -25
```

Drill into the largest children, usually the home directory, workspaces, `/private/var` and `/Library`. These totals are fine for finding leads but inflated by clones.

## 3. Count clones once

[dua-cli](https://github.com/Byron/dua-cli) 3.0.3+ counts fully shared clones once with `--deduplicate-apfs-clones`. Run it without installing anything globally:

```sh
mise x aqua:Byron/dua-cli@3.0.3 -- dua aggregate -x --deduplicate-apfs-clones ~/Library ~/Development ~/.cache
```

- Within one run, each clone family is charged to a single path, and the total is their real combined footprint. A large drop compared with `du` means the lead is mostly clones.
- It does not let you choose which path a clone family is charged to. A small result for one directory does not prove that deleting it frees that amount.
- It only collapses *unmodified* full-file clones. CoW-modified clones (for example, cloned audio files whose tags were edited in place by `beets`) count in full again even when >99% of physical extents remain shared—in practice, `dua --deduplicate-apfs-clones` reported 602 GiB across two trees whose actual mapped physical data was 330.8 GiB.

## 4. Estimate a specific deletion

For regular uncompressed files, macOS reports a per-file *private size* (`ATTR_CMNEXT_PRIVATESIZE`): data-fork bytes not shared with any clone or snapshot. `dundee/gdu`'s `--exclusive-size` queries it on macOS in releases after `5.39.0` (`5.39.0` does not include macOS support yet). Note that Homebrew GNU `coreutils` installs its own `gdu` (GNU `du`), which shadows `dundee/gdu` on `PATH` unless invoked explicitly through `mise x`:

```sh
mise x aqua:dundee/gdu@<version> -- gdu --exclusive-size --non-interactive <candidate>
```

Until a `gdu` release with macOS `--exclusive-size` ships (or when private size is otherwise unavailable), leave the per-deletion reclaim estimate unknown and rely on `dua --deduplicate-apfs-clones` for combined footprint or the post-deletion free-space change for reproducible data.

Summed private sizes are a defensible lower bound **only** for verified unshared, uncompressed file data whose hard links all disappear in the deletion set:

- **Hard links:** a link outside the deletion set keeps the file's data alive even when its private size is nonzero, and multiple links to the same inode inside the deletion set must be counted once; check link counts and inodes (`stat -f '%l %i %N'`) when hard links are possible.
- **Compressed files (`UF_COMPRESSED` / `decmpfs`):** APFS stores compressed data outside the data fork and reports private size `0`, so tools like `gdu --exclusive-size` fall back to reporting the file's full allocated size. That can overcount compressed files that are cloned or retained by a snapshot. The same fallback occurs when private size cannot be read.
- **Local snapshots:** `ATTR_CMNEXT_PRIVATESIZE` returns `0` for every file pinned by a local APFS Time Machine snapshot, so private-size queries cannot measure clone sharing whenever local snapshots exist.
- **Internal clones:** if the deletion set holds every clone of a file (with no clone or snapshot outside it), summing private sizes undercounts those bytes because none of the clones is private on its own.

Report those gaps (compressed files, external hard links, local snapshots, unreadable entries, or unverified clone groups) as uncertain rather than presenting a raw total as a guaranteed minimum. Keep extent mapping optional and use it only when a high-stakes decision requires verifying actual physical sharing between APFS trees (especially with local snapshots present): issue read-only `F_LOG2PHYS_EXT` (`fcntl` 65, using macOS `#pragma pack(4)` `struct log2phys`) to map physical `(l2p_devoffset, l2p_devoffset + l2p_contigbytes)` ranges and union the intervals.

For reproducible data such as caches and build output, the observed container free-space change after deletion is the most reliable measurement. For data that cannot be recreated, the decision is whether to keep it, and a byte estimate rarely changes that.

## Common large owners

- **VMs and containers:** Docker Desktop, Colima, OrbStack, UTM and Parallels keep large disk images. Match each image to a registered machine (`colima list`, `docker context ls`), check `~/.colima/_lima/_disks` for orphaned Colima datadisks (left behind whenever `colima delete <profile>` runs without `--data`), follow the scoped Docker cleanup, guest trim, and VM power-state rules in [Common causes](common-causes.md#vms-and-containers), and remeasure both host disk image allocation (`du -k <image>` or `ls -ls <image>`) and container free space.
- **Package and toolchain caches:** Homebrew, mise, mbx, pnpm, npm, Cargo, Go, Xcode `DerivedData` and simulators. Use the owner's preview (such as `brew cleanup --dry-run`), and vet `mise` candidates before uninstalling exact versions (see [Common causes](common-causes.md#package-and-toolchain-caches)). For pnpm, `pnpm store path` (or a project's `node_modules/.modules.yaml`) locates the store.
- **Build output:** `target/`, `node_modules/`, `.build/`, `dist/`. Resolve the *innermost* repo and candidate-relative path (`toplevel=$(git -C "$dir" rev-parse --show-toplevel); rel=$(git -C "$dir" rev-parse --show-prefix); rel=${rel%/}`)—not an outer workspace repo, which can falsely report nested paths as ignored—then confirm `$rel` is non-empty with `git -C "$toplevel" check-ignore -q "$rel"` and `git -C "$toplevel" ls-files -- "$rel"`. Use scoped commands such as `cargo clean --target-dir <dir>`. Check `lsof -nP +D <dir>` on small trees.

## Snapshots, backups, and prevention

Before deleting any local APFS snapshot, verify backup state and scope the exact volume and snapshot:

```sh
tmutil status                                  # confirm Running = 0 (no active backup)
diskutil apfs list                             # identify the Data volume identifier (e.g. disk3s5)
diskutil apfs listSnapshots /System/Volumes/Data
tmutil listlocalsnapshots /
```

Also verify the latest completed backup. `tmutil latestbackup` requires root and Full Disk Access—do not elevate privileges just to measure; if it is unavailable, check Time Machine settings with the user and treat backup recency as unknown until confirmed.

`listSnapshots` also lists OS-update and third-party snapshots. Target only `com.apple.TimeMachine.*.local` snapshots unless the user knowingly approves another owner's. With explicit approval naming the volume and snapshot UUID, remove only that snapshot where supported:

```sh
sudo diskutil apfs deleteSnapshot <diskNsN> -uuid <uuid> -wait
```

`-wait` waits for space reclamation to complete before returning. Contrast this with `tmutil deletelocalsnapshots <date>` (which deletes matching-date snapshots on every mounted disk) and `tmutil deletelocalsnapshots <mount_point>` (which deletes all local snapshots on that disk).

- **Shared snapshot blocks:** multiple snapshots can reference the same deleted blocks, so removing one snapshot may free little until every snapshot pinning those blocks is gone.
- **Thinning by amount:** `tmutil thinlocalsnapshots / <bytes> <urgency 1-4>` works without `sudo`, but stops once macOS considers the requested amount reclaimed—so it can meet a target while leaving the largest retaining snapshot in place.
- **Diagnosing backup churn:** when backups are slow or local snapshots grow rapidly, inspect `backupd` logs to see the exact `Current:` file being copied (invoke `/usr/bin/log` explicitly because `log` is a zsh builtin):

  ```sh
  /usr/bin/log show --info --style compact --predicate 'subsystem == "com.apple.TimeMachine" && process == "backupd"' --last 2h
  ```

  Flag continuously written multi-GB SQLite databases (such as app or agent state DBs) included in Time Machine: local APFS snapshots pin the churned blocks on `Data`, and backup runs can re-copy the entire file to the backup destination (especially costly on hourly schedules over SMB; check the configured destination and schedule before attributing network traffic).
- **Spotlight on cache volumes:** macOS indexes new volumes by default, and an index of a busy build volume can reach many GiB. `du` skips it without root, so it shows up as used space you cannot attribute. Check `mdutil -s <volume>`; the size needs `sudo du -sh <volume>/.Spotlight-V100`. With approval, `sudo mdutil -i off <volume>` then `sudo mdutil -X <volume>` turns indexing off and deletes the index.
- **Exclusions vs. quotas:** `tmutil isexcluded <path>` checks backup exclusion. A path-level exclusion (`tmutil addexclusion <path>` sticky, or `-p <path>` fixed-path; `-p` and `-v` require root and Full Disk Access) omits the path from future Time Machine backups, **not** from local APFS snapshots on that volume—deleted blocks under an excluded path can still stay pinned in local snapshots. A volume-wide exclusion (`tmutil addexclusion -v <volume>`) excludes an entire separate volume from Time Machine and avoids Time Machine local snapshots on it, preventing snapshot-pinned bloat; however, APFS volumes in one container still share pool capacity unless bounded with a hard volume quota (`diskutil apfs addVolume ... -quota <size>`). Do not place a hard APFS volume quota beneath live ext4 VM disk images (hitting host `ENOSPC` mid-write risks guest ext4 corruption); instead, set a `docker.builder.gc` cap plus a `provision:` prune/`fstrim` timer in existing profiles (`~/.colima/<profile>/colima.yaml` or `colima start <profile> --edit`, restarted to apply) and in `~/.colima/_templates/default.yaml` for new profiles, and pass `--data` to `colima delete <profile>`. See [Prevention and caps](common-causes.md#prevention-and-caps) for verification steps.

## After cleanup

Rerun `diskutil info` on the same path and compare *Container Free Space*. Report unique live data removed (when measurable; otherwise unknown), observed container free-space gain, and estimated snapshot-held data separately. If less space returned than expected, the usual causes are snapshots (including shared blocks across multiple snapshots), clones or hard links kept elsewhere, files still held open (`lsof +L1`), and guest images that have not been trimmed or compacted.
