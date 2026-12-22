# Common causes

These came up repeatedly in real cleanups. Each entry says how to spot the cause, the owner's preview and cleanup commands, and what went wrong in practice. Preview first and get approval for each batch. When the same cause keeps growing back, also propose a way to cap it.

## Space that doesn't come back

Check these first when a cleanup frees less than expected. They were the largest single effect in practice.

- **Local snapshots (macOS):** Time Machine keeps local APFS snapshots, and deleted files stay pinned in them. In one cleanup, about 380 GiB of deleted build output freed almost nothing until two old snapshots were removed, raising free space from 92 to 416 GiB. Multiple snapshots can share the same deleted blocks, and a reboot does not reliably clear them. Continuously written multi-GB SQLite databases (such as app or agent state DBs) included in Time Machine also drive snapshot bloat by pinning churned blocks on `Data` and can trigger repeated full-file backup copies on scheduled runs. Follow the verification, `backupd` log diagnostics, exact UUID deletion, and thinning guidance in the [macOS guide](macos.md#snapshots-backups-and-prevention).
- **Btrfs and ZFS snapshots** behave the same way. See the Linux guide.
- **Clones and hard links:** `du` overstated real use by 2× to 50× on cloned trees. Examples: a media library and its imported copy, browser code-signing clones, and staging directories that tool updaters left behind. On macOS, count clones once before ranking (see the macOS guide).
- **VM and container disk images** don't shrink when the guest deletes data. The guest must trim the verified data mount before host space returns.
- **Files still open** after deletion: `lsof +L1`.

## VMs and containers

- **Docker build cache** is usually the largest reclaimable item inside a Docker VM (Colima, Lima, Docker Desktop, OrbStack). It showed up as tens of GiB per builder. Start with `docker context ls` and inspect every running context—not just `default`, which may point to an inactive socket while a named Colima profile is active—using `docker --context <context> system df -v`, `docker --context <context> buildx ls`, and `docker --context <context> buildx du --builder <builder>`. Because a named Buildx builder can span multiple endpoints/nodes beyond one context, verify its endpoints (`docker --context <context> buildx inspect <builder>`) against the approved scope before pruning. Always prune by explicit context and builder name (`docker --context <context> buildx prune --builder <builder> --all`, naming the exact inspected builder including the daemon's builder) rather than an unqualified `docker builder prune --all`, which can target whichever builder is currently selected.
- **Scoped Docker image removal (no blanket `docker image prune --all`):** inspect images in the target context first (`docker --context <context> image ls --digests`, `docker --context <context> image inspect <id>`). Remove specific images with `docker --context <context> image rm <image-id-or-ref>` only when backed by evidence of recovery:
  - a **pullable immutable digest** verified in its registry (for example `docker buildx imagetools inspect <repo@sha256:...>`);
  - a **checksum-verified archive** of that exact image (for example `docker --context <context> image save -o <archive.tar> <ref>` with a recorded archive checksum and its `manifest.json` `Config` entry matching the image ID; keep the archive off the same pool/container or it frees nothing); or
  - a **complete rebuild recipe and inputs** (Dockerfile, build context, pinned base/dependencies, and build arguments still present).
- **Preserve containers, volumes, and unresolved images:** leave containers, volumes, and any image with unresolved provenance untouched unless the user explicitly decides to discard them.
- **Trim the verified guest data mount and restore VM state:** record the VM's prior power state first (`colima list`, `limactl list`). If a VM is stopped, starting it for cleanup and trim must be part of what the user approves; restore its prior stopped state afterward. Inside the guest, verify which mount backs the container data (`findmnt` / `df -h` in `colima ssh`) and trim that mount (`colima ssh [--profile <name>] -- sudo fstrim -v <mount>`). In Colima (`vz`), `/dev/vdb1` (`/mnt/lima-colima` for `default`, `/mnt/lima-colima-<profile>` for named profiles, backing `/var/lib/docker`) supports discard (`lsblk -D`) but mounts `rw,relatime` without `discard` and only runs `fstrim.timer` weekly (and never on stopped VMs), so without trimming the host disk image keeps its allocation. Measure **both** host disk image allocation (`du -k <image>` / `ls -ls <image>` on macOS, `du -B1 <image>` on Linux) **and** storage-pool free space afterward.
- **It grows back.** One builder reached 60 GiB again within a week. Propose a cap: `builder.gc` in `daemon.json` for the default `docker` driver, the builder's BuildKit configuration for `docker-container` builders, or a scheduled prune. For Colima, apply `docker.builder.gc` (Colima maps `docker:` directly to `daemon.json`) and a `provision:` prune/`fstrim` timer to existing profiles in `~/.colima/<profile>/colima.yaml` (or `colima start <profile> --edit`, restarted to apply), and set `~/.colima/_templates/default.yaml` for future profiles—rather than putting a hard host volume quota beneath live ext4 disk images.
- **Stale VMs and orphaned disks:** more disk images than registered machines (`colima list`, `limactl list`) is common—`colima delete <profile>` without `--data` retains the Lima disk and store metadata (`~/.colima/_lima/_disks/colima/datadisk` and `~/.colima/_store/colima.json` for the `default` profile, or `colima-<profile>/datadisk` and `colima-<profile>.json` for named profiles), silently leaving orphaned disks behind. A disk with no registered machine is not automatically disposable, so trace it to its project first. Retire a known-unneeded VM through its tool with explicit data removal (`colima delete <profile> --data`).

## Build output

- **Multiplied across worktrees.** Rust `target/`, `.zig-cache/`, `node_modules/` and similar output exist once per working copy. Agent worktrees and review scratch copies multiply them quickly: one cleanup found 94 Rust `target` directories and 39 Zig caches. When scanning with `find`, prune `.git` and large non-build dirs (and `node_modules` when searching only for `target/`): `find <root> -type d \( -name .git -o -name node_modules \) -prune -o -type d \( -name target -o -name .zig-cache \) -prune -print` (move `-name node_modules` from the first group to the second when scanning for JS dependencies too). Resolve both the *innermost* repository root and the candidate's path relative to it (`toplevel=$(git -C "$dir" rev-parse --show-toplevel); rel=$(git -C "$dir" rev-parse --show-prefix); rel=${rel%/}`), then confirm `$rel` is non-empty, ignored from that toplevel (`git -C "$toplevel" check-ignore -q "$rel"`), and holds no tracked files (`git -C "$toplevel" ls-files -- "$rel"`). Checking from a subdirectory can falsely report nested paths such as `apps/desktop/target` as not ignored, while checking from an outer workspace repo can falsely report nested-repo paths as ignored even when the inner repo does not ignore them. Also check that no build is running and look for hand-written files inside the directory.
- **Cleanup:** prefer the toolchain's command (`cargo clean`) or delete the verified directory. If removal fails on a unit-test fixture directory with mode `000` (for example a simulated unreadable `lost+found`), run `chmod -R u+rwx <dir>` before deleting it. Deleting the build output of a retired worktree is usually the biggest safe win. Use `repo-workspace` to retire the worktree itself.
- **Prevention:** remove build output when a worktree is retired, and keep scratch builds out of long-lived directories.
- **Small `/tmp` (Linux):** a RAM-disk `/tmp` (tmpfs, often with a size limit or quota) runs out of space quickly during large builds and fails with `ENOSPC` or `EDQUOT`. Check `findmnt -T /tmp` and point build output at the real disk, for example with `CARGO_TARGET_DIR`.

## Package and toolchain caches

Mostly reproducible, but each has its own cleanup command, and some remove more than a cache:

| Owner | Inspect / preview | Clean |
|---|---|---|
| Homebrew | `brew cleanup --dry-run` | `brew cleanup` (add `--prune=all` for every cached download) |
| mise | `mise prune --dry-run` / `mise ls --prunable` (candidate list), `du -sh "$(mise cache path)"` | `mise uninstall <tool@version> ...` (exact vetted versions); `mise cache prune` or `mise cache clear` for downloads |
| mbx | `mbx cache stats`, `mbx stats`, `mbx gc --dry-run` | `mbx gc`; untracked dirs in `targets/v1` lacking `.json` sidecars can exceed `gc.max_total_size` and stay invisible to `mbx gc`. When the cache and a deleted checkout are on different filesystems, mbx still counts it as live (`0 stale`); compare each `targets/v1/*.json` `workspace_root` with disk and clear confirmed-deleted ones with `mbx cache remove <path>` |
| uv | `du -sh "$(uv cache dir)"` | `uv cache prune` (dangling entries and cached environments, which uv recreates), `uv cache clean` |
| pnpm | `pnpm store path` | `pnpm store prune` |
| npm | `du -sh ~/.npm/_cacache` | `npm cache clean --force` |
| Go | `go env GOCACHE GOMODCACHE` | `go clean -cache`; `-modcache` also deletes downloaded modules |
| Nix | `nix-store --gc --print-dead` | `nix-store --gc`. `nix-collect-garbage -d` also deletes old generations, which removes rollback points. |
| Xcode | `~/Library/Developer/Xcode/DerivedData` | delete DerivedData |
| Xcode simulators | `xcrun simctl list devices unavailable` | `xcrun simctl delete unavailable` deletes those devices with their apps and data, so it needs a decision |
| pacman | `paccache -d -k2` | `paccache -r -k2` |
| systemd journal | `journalctl --disk-usage` | `journalctl --vacuum-size=<size>` permanently deletes archived logs and leaves active files, so it is a retention decision |

A cache's size is not what its cleanup frees: prune commands keep what is still in use. Report the preview's number, not the directory size. If a `mise` shim (`go`, `pnpm`, `dua`, etc.) errors because no global version is pinned, invoke it via `mise x <tool> -- ...`. Watch for binary collisions on `PATH` too—for example, Homebrew GNU `coreutils` installs `gdu`, shadowing `dundee/gdu` unless called via `mise x aqua:dundee/gdu@<version> -- gdu ...`.

**Vetting `mise` candidates:** treat `mise prune --dry-run` / `mise ls --prunable` as a candidate list drawn only from configs `mise` has loaded (`tracked-configs`), tool stubs it has run (`tracked-stubs`), and observable running processes. Before removing anything, cross-check candidates against retained-project version files (`mise.toml`, `.tool-versions`, `rust-toolchain.toml`) and defaults owned by external toolchain managers (such as `rustup`'s default channel via `rustup toolchain list` / `rustup show`). Refresh the preview right before acting and remove exact vetted versions with `mise uninstall <tool@version>` rather than blanket `mise prune`. In practice, both the default Rust channel and retained-worktree pins have appeared in a real preview, and exact selection avoided removing them.

## Prevention and caps

When a cache, build store, or VM keeps growing back, verify any preventive measure at the **ordinary entry point**—not just by reading a config file:

- Check effective settings, `PATH`, and wrapper/shim resolution (`which -a <tool>`, `command -v <tool>`, environment variables) not only in the current shell, but also under a clean login shell (`env -i HOME="$HOME" USER="$USER" PATH="/usr/bin:/bin:/usr/sbin:/sbin" <login-shell> -lc 'which -a <tool>'`) and through the actual parent/agent entry point (`ps eww -p <pid>` inspects a process's launch-time environment, which misses later in-process `PATH` changes). A current `zsh` session's `~/.zshenv` can mask a broken login `PATH` inherited by GUI apps and non-login `bash` agents.
- Verify a tool's `doctor` or self-check warnings against the real `PATH`/wrapper chain rather than trusting them at face value (for example, `mbx doctor` flags a missing shim even when `mise` `[wrappers.cargo]` is active).
- Run a small representative build or write to confirm outputs actually go through the configured cache or target path instead of bypassing it.

Distinguish the four common space controls because they behave differently:

- **Periodic collection budget:** a soft size or age limit enforced by a tool's garbage collector (such as build-cache GC); active builds can temporarily exceed it between sweeps.
- **Volume quota:** a hard ceiling enforced by the filesystem on a volume or subtree; writes fail with `ENOSPC`/`EDQUOT` at the limit. Do not place a hard volume quota beneath live ext4 VM disk images (such as Colima `datadisk` files): hitting host `ENOSPC` mid-write risks guest ext4 corruption.
- **Path-level backup exclusion:** omits a file or directory from future backups, **not** from local filesystem snapshots—blocks deleted under an excluded path can still stay pinned in local snapshots.
- **Volume-wide exclusion:** excludes an entire separate volume from backups and (on macOS) avoids local Time Machine snapshots on it; however, volumes sharing one storage pool or APFS container still share free space unless bounded by a quota.

See [Snapshots, backups, and prevention](macos.md#snapshots-backups-and-prevention) for macOS APFS and `tmutil` commands.

## AI models

Local model stores often hold hundreds of GiB, frequently across several apps: Hugging Face (`~/.cache/huggingface`), Ollama (`ollama list`), LM Studio (`lms ls`) and app-specific caches.

- `hf cache prune --dry-run` finds detached revisions and incomplete downloads. In practice that was about 30 GB.
- Different quantizations or variants of one model are deliberate choices, not duplicates. A matching name and size does not prove two files are identical, so compare hashes before calling something a duplicate.
- Treat models as needing a decision. They are reproducible but can be large and slow to download again, and some have been removed upstream.

## Application data

- **Media apps** such as music and video streaming apps can keep tens of GiB of cache. Clear it through the app's own storage setting, which keeps downloads the user chose. Don't delete the folder.
- **Updater or installer staging:** abandoned staging directories from a failed plugin or app update can pile up thousands of copies, and side-by-side updaters (for example Autodesk Fusion under `~/Library/Application Support/Autodesk/webdeploy/production/`) can leave full prior versions (~11 GiB each) sitting next to the symlinked active `.app`. Uninstall or clean through the owning tool first, then remove what is left only after confirming nothing (including active symlinks) references it.
- **Agent and CLI scratch directories:** temporary directories such as `/private/tmp/claude-<uid>` and per-user `/private/var/folders/.../T` frequently accumulate tens of GiB of scratch outputs and logs. Check open file handles (`lsof`) and active sessions before removing them.
- **`~/.cache` and similar folders** are not automatically disposable. Research data, benchmark results and model checkouts end up there too, so attribute contents before calling them cache.
- **Agent and IDE history** (conversation databases, session logs) is user data. Report it and keep it; if a multi-GB SQLite state database is written continuously and included in Time Machine, flag the backup and snapshot churn for the user rather than deleting it.

## Windows specifics

- **Hibernation file, pagefile and storage reserve** count as used space: several GiB each, visible with `powercfg /a`, `Get-CimInstance Win32_PageFileUsage` and `DISM /Online /Get-ReservedStorageState`. Changing them is a system decision, not a cleanup.
- **Don't use `compact /s` to measure.** It follows junctions and overcounted about fivefold.
- **WinSxS** is mostly hard links. See the Windows guide.
