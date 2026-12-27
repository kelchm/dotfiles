# Profiles and ownership

A profile supplies module defaults on initialization. Every resulting switch is saved in the machine's chezmoi config, including both `true` and `false`. Later changes to a profile's defaults do not reset those machine choices; newly introduced modules receive their profile defaults on reinitialization.

| Module | Owns | Standalone | Omarchy |
| --- | --- | --- | --- |
| `desktop` | Personal Hyprland input/appearance overrides (Omarchy only) | Off | Off |
| `git` | Personal Git include, its include block, and a bounded 1Password block in SSH config (the `git` module owns both) | On | On |
| `agents` | Shared instructions/skills, the OpenCode Go provider invariant, and Claude and Codex settings | On | On |
| `tools` | mise harnesses, gh, uv, `mbx` Cargo wrapper (except Intel macOS), Cargo build defaults, updater environment, harness update task; on macOS, `hidden-display`, daily SQLite backup LaunchAgent, and Time Machine exclusions | On | On |
| `runtimes` | Global Node LTS, Python 3.12, Python environment and Rust version-file settings | On | Off |
| `tools-re` | REA CLI, Ghidra on macOS, and local skill when `agents` is enabled | Off | Off |
| `shell` | Bash/Zsh/Fish/PowerShell startup files and shared shell environment | On | Off |
| `prompt` | Personal Starship configuration | On | Off |
| `terminal` | Ghostty, iTerm2, Windows Terminal, and T3 theme files | On | Off |
| `editor` | EditorConfig and shared VS Code preferences | On | Off |
| `packages` | Homebrew/WinGet package manifests | On | Off |

OS filtering applies after module selection. For example, enabling `terminal` on Linux adds Ghostty and the T3 theme, but never iTerm2 or Windows Terminal.

## Machine choices

Use `chezmoi edit-config` to edit `~/.config/chezmoi/chezmoi.toml` (the platform's chezmoi config directory on Windows). The editor comes from `$VISUAL`/`$EDITOR`, including Omarchy's configured editor. An Omarchy configuration starts with:

```toml
[data]
profile = "omarchy"
name = "Matthew Kelch"
email = "your-email@example.com"
signingMethod = "none"
signingKey = ""
sshAgent = "system"       # or "1password", independently of Git signing
bootstrap = true

[data.modules]
git = true
agents = true
tools = true
runtimes = false
tools-re = false
shell = false
prompt = false
terminal = false
editor = false
packages = false
desktop = false
```

Set any switch and review `chezmoi diff` before applying. `runtimes` and `tools-re` require `tools`; `desktop` requires the `omarchy` profile. Disabling a module stops managing its targets and running its bootstrap scripts; it does not delete files already deployed or uninstall tools. To relinquish a managed key in mise, remove it from the local global config after disabling its owning module. There is no automatic destructive cleanup.

Changing `profile` alone does not reset persisted module choices. To adopt a new profile's defaults, remove `[data.modules]`, change the profile, and run `chezmoi init`. OS/profile and dependency checks run during initialization and ordinary rendering/apply, including after direct local-config edits.

## Bootstrap

`bootstrap = true` enables the existing ordered scripts, gated by their modules and OS:

1. Install Homebrew/WinGet packages (`packages`) and missing Ghidra packages on macOS (`tools-re`; no Linux package provisioning).
2. Install missing mise tools and refresh shims/command wrappers (`tools`). This does not upgrade existing versions.
3. Seed the macOS keychain token (`tools`; requires 1Password CLI access).
4. Select Fish as the macOS login shell (`shell`; may require sudo).
5. Remove legacy RTK hooks, global tool requests, and installations (`agents`; macOS/Windows only).
6. Install `github/gh-stack` (`tools`) at the version pinned in `.chezmoidata.toml`, replacing any other installed version so it matches its agent skill.
7. Build and install `~/.local/bin/hidden-display` from `~/.local/share/hidden-display/hidden-display.m` (`tools`; macOS only, requires Xcode Command Line Tools).
8. Apply optional per-machine `[data.mbx]` settings via `mbx settings set` (`tools`; skipped on Intel macOS) and, on macOS when `cache_dir` is under `/Volumes/<Name>`, run a non-blocking check for APFS mount/quota, Time Machine exclusion, snapshots, and Spotlight indexing (it adds a `.metadata_never_index` marker when the volume holds only the cache).
9. Load or reload the daily SQLite backup LaunchAgent `io.kelch.sqlite-daily-backup` via `launchctl bootout`/`bootstrap` (`tools`; macOS only; skips non-blockingly when `gui/<uid>` is inactive).
10. Reconcile declarative macOS Time Machine exclusions from `~/.config/timemachine/exclusions.toml` via `tm-exclusions apply` (applies unprivileged sticky exclusions and prints missing `sudo tmutil` commands non-blockingly; `tools`; macOS only).
11. Load the shared Colima LaunchAgent on Macs that declare `[data.colima]` and register the Spark builder when available (`tools`, POSIX).

Set `bootstrap = false` to apply only configuration. `chezmoi apply --exclude scripts` also skips scripts for one invocation. Bootstrap scripts use `run_onchange_`; they run when their rendered contents change, rather than on every apply.

GitHub extension installation reports problems and lets apply continue. After fixing the problem, retry with:

```bash
mise exec -- gh extension install github/gh-stack --pin "$(chezmoi execute-template '{{ .dotfiles.pins.ghStack }}')"
```

Existing gh-stack installations are preserved. Updating an existing installation/pin is a separate manual action.

## Merge boundaries

Git reads Omarchy's `~/.config/git/config` before `~/.gitconfig`. A bounded include block at the beginning of `~/.gitconfig` loads `~/.config/git/dotfiles.gitconfig`. It overrides lower-priority XDG defaults; explicit machine settings and conditional includes later in `~/.gitconfig` keep their higher precedence. Existing credential helpers, conditional includes, and unrelated settings remain in place. Edit personal settings through the managed include; leave credential helpers and machine-specific preferences in the existing Git config. The include does not append another Windows credential helper.

The global gitignore (`~/.config/git/ignore`) gets `mise.local.*` and `mise.*.local.*`, which cover mise's personal config and lockfiles. These are never committed. Other lines in the file stay as they are. Git doesn't read this file if `core.excludesFile` points somewhere else.

The mise `modify_` template owns the declared shared keys, not the complete file. It preserves unrelated tools, settings, environment entries, and tasks. For a managed tool table it updates the version while retaining machine options such as `os`, `virtualenv`, and install environment. Alias migration carries those options to the selected tool name. Omarchy uses its stock `gh` and `opencode` keys so the user config overrides the system entries; because its `opencode` resolves to the GitHub backend, the merge drops the npm-only `allow_builds` option there. Standalone uses pinned `aqua:cli/cli` and explicit `npm:@opencode/cli`. Both profiles use the `antigravity-cli` registry key and run the CLI as `agy`. Alias migration removes alternate declarations and leaves installed copies available for manual cleanup after checking command resolution.

On a change, the merge serializes TOML and removes comments. Once compliant, the original file is kept byte-for-byte. `upgrade.auto_prune = false` is enforced on every profile to keep upgrades from deleting directories used by running processes. Both profiles set `minimum_release_age = "0s"` in the global mise configuration, replacing any previous value for that setting. `harness:update` explicitly requests immediate upgrades for the harnesses.

OpenCode's merge rule enables `opencode-go` when there is an allowlist and removes it from a denylist. Existing `opencode.json` and `opencode.jsonc` are both supported; missing files are left missing, so apply does not add a second global config. Local providers and default models stay local. A changed JSONC file is normalized to JSON; an already-compliant file keeps its comments. Connect providers once per machine; credentials are never in the repo.

Claude's merge rule (`~/.claude/settings.json`, mode `0600`) sets top-level `autoCompactWindow` to `1000000` and `switchModelsOnFlag` to `false`, creating the file if absent while preserving all other settings (including `env` and per-model `modelSettings`). With `switchModelsOnFlag` off, a turn that Claude's safeguards flag no longer moves to the fallback model by itself: interactive sessions ask what to do, and sessions that can't show the prompt (such as `claude -p`) end the turn with an error. Once compliant, the original file is kept byte-for-byte.

The Codex merge sets `model_context_window = 872000` at the top level and disables OpenAI's built-in GitHub connector (`[apps.connector_76869538009648d5b282a4bb21c3d157]`, `enabled = false`) in `~/.codex/config.toml` (mode `0600`), leaving `[features]` and other ChatGPT apps intact. Codex derives the auto-compaction threshold from the model's context window unless a separate local override is set. Adding missing managed entries when `[apps]` is absent preserves the existing file's formatting and comments; merging into an existing `[apps]` table or replacing a non-compliant value reserializes the TOML and drops comments, while preserving other settings (including sibling keys). Once compliant, the original file is kept byte-for-byte.

Antigravity, Claude, Codex, and Pi render the shared working agreements into their own global instructions (`~/.gemini/AGENTS.md` for Antigravity, which T3 Code also mirrors into each Antigravity instance profile). Grok has no file here; it reads `~/.claude/CLAUDE.md` through its Claude compatibility, so it also gets the Claude-only sections. Skills have one copy in `~/.agents/skills`, relative links for Claude, Codex, and Pi, and `~/.gemini/config/skills.json` pointing Antigravity directly at `~/.agents/skills` (so `agy` reads skills directly without crossing a `--gemini-dir` symlink, both standalone and in T3 Code's isolated profiles). `gh-stack` is GitHub's own skill, downloaded at the commit of the extension release pinned in `.chezmoidata.toml`. Skill directories are additive: Omarchy's existing skill links and Codex's built-in `.system` directory remain in place. Other agent settings, credentials, sessions, Antigravity plugins/MCP config, Pi model definitions, and OpenCode local providers remain machine-owned. The exceptions are local inference hosts: `~/.pi/agent/extensions/spark.ts` (home-lab Sparks) and `~/.pi/agent/extensions/talaria.ts` (Talaria) list whichever models each serves and register nothing when unreachable or unconfigured.

## Reverse engineering

`tools-re` is off in both profiles and requires `tools`. Set `tools-re = true` under `[data.modules]` with `chezmoi edit-config`, review `chezmoi diff`, and apply. Chezmoi owns the declarations and a locally maintained CLI-first skill shared by Antigravity, Claude, Codex, and Pi when `agents` is enabled. Mise installs the pinned [REA CLI](https://github.com/morluto/rea). On macOS, Homebrew installs Ghidra and its matching JDK from `~/.config/reverse-engineering/Brewfile`, independently of the baseline `packages` module.

REA 6.8.0 needs Node `^22.23.4 || ^24.22.1 || >=26.12.1`, and this module doesn't install it. With `runtimes` enabled, run `mise upgrade node` if the installed LTS is older. Otherwise, select a supported global version, for example `mise use -g node@24`. The REA install allows Frida's build script for native instrumentation.

Bootstrap installs tools on first apply and when the corresponding declarations change. To install missing tools with bootstrap disabled, or restore a tool removed since the last bootstrap run, apply the declarations and run:

```bash
mise install
# macOS only; installs missing packages without requesting upgrades:
brew bundle --file="$HOME/.config/reverse-engineering/Brewfile" --no-upgrade
```

`--no-upgrade` suppresses explicit upgrades; Homebrew may still update dependencies required to install a missing package.

REA is an optional analysis driver, with built-in JavaScript/artifact inspection and structured evidence. Ghidra provides native decompilation and also works directly through its GUI or headless scripting API. `ghidraRun` starts the GUI; the skill's native guide covers headless analysis without changing the machine's global Java environment. Native engine provisioning on Linux and Windows is not implemented by this module.

This module does not register REA MCP globally, including in Pi. No registration or client restart is needed for CLI use. Keep any future MCP opt-in in the project's configuration, using the managed REA installation; verify the chosen harness's project-scoping support first. The locally owned skill replaces the upstream workflow so missing MCP tools do not trigger setup or registration repair. Do not run REA's setup, updater, or uninstaller against this managed installation. Changes to declarations and instructions belong in this repository; mise and Homebrew perform installation. Disabling the module preserves installed tools and deployed files.

Earlier versions documented global REA registration. On a machine that used it, remove only the `rea` server entry with that client's native MCP removal command or a scoped configuration edit; preserve other servers, credentials, and the chezmoi-managed skill.

The REA version belongs in `dotfiles.pins.rea` in `.chezmoidata.toml`; `harness:update` leaves it pinned. Ghidra follows Homebrew's formula. REA 6.8.0 accepts only Ghidra 12.1.x, while Homebrew supplies 12.2. Direct Ghidra analysis remains available; the local skill uses that route when REA rejects the installed version. A newer REA release can be tested and pinned when published. See the [released provider requirements](https://github.com/morluto/rea/blob/rea-agents-6.8.0/docs/installation.md#ghidra).

## Extra tools (Cargo, `mbx`, `hidden-display`, and macOS backups)

The `tools` module also deploys helpers alongside the core harnesses:

- **Cargo defaults (`~/.cargo/config.toml`):** leaves debug information out of dev and test builds of every Rust project (`[profile.dev] debug = 0`). It was roughly 40–50% of the build data in the projects measured, and each worktree writes its own. Panics still name the file and line, but backtraces lose line numbers and debuggers show little. This file overrides a project's `Cargo.toml`; release builds are unaffected. To get debug information back, set `CARGO_PROFILE_DEV_DEBUG=2` for one command, or `[profile.dev] debug = 2` in the project's own `.cargo/config.toml`. The first apply replaces an existing `~/.cargo/config.toml` without asking, and Cargo prefers an old `~/.cargo/config` (no extension) over it, so check for both before enabling `tools` on a machine with its own Cargo settings.

- **Mr. Boxington (`~/.config/mise/conf.d/mbx.toml`):** deployed on Apple Silicon macOS, Linux, and Windows (skipped on Intel macOS, where `mr-boxington` has no release binary). Pins `mr-boxington` in `.chezmoidata.toml`, uses `mbx`'s native per-OS cache directory (`~/Library/Caches/mbx`, `~/.cache/mbx`, `%LOCALAPPDATA%\mbx`) by default, and adds a `[wrappers.cargo]` command wrapper (`MBX_CARGO_SHIM_MODE=1`) so plain `cargo` runs share cached compilations and copy-on-write outputs on APFS, Btrfs, XFS, or ReFS Dev Drive (hard links and some copies on ext4; copies on plain NTFS; on Windows, managed `target` links are symlinks, or junctions when Windows denies the symlink privilege). Projects that set `CARGO_TARGET_DIR`, `--target-dir`, or `build.target-dir` keep their own target directory, but `mbx` still removes unused build units from it (list it in `target.keep` to prevent that); `build.build-dir` is also left intact (with the check lane disabled). Bypass `mbx` for one command with `MBX_DISABLE=1 cargo ...` (or `$env:MBX_DISABLE="1"; try { cargo ... } finally { Remove-Item Env:MBX_DISABLE }` in PowerShell). After enabling or updating without bootstrap, run `mise install && mise reshim`. For `rust-analyzer` background checks, run `mbx setup` interactively (choose *Create the shim without activating it* so mise's wrapper stays authoritative).

  **Optional per-machine `[data.mbx]` settings:** by default `mbx` owns its own `config.toml` and disk-proportional budgets. To declare machine-local `mbx` settings in `chezmoi.toml` (`chezmoi edit-config`), add `[data.mbx]` using `mbx`'s native setting names (flat or nested tables; lists are joined for `mbx settings set`):

  ```toml
  [data.mbx]
      cache_dir = "/Volumes/BuildCache/mbx"
      "gc.incremental_max_size" = "15GiB"
      "gc.max_size" = "15GiB"
      "gc.min_free_size" = "10GiB"
      "gc.rustc_max_age" = "90d"
      "target.max_age" = "1d"
      "target.max_size" = "30GiB"
  ```

  These values are a starting point for a 60 GiB build volume with one or two active worktrees. Without its own volume, `mbx` scales its limits to the main disk, and the defaults usually need no changes.

  - **Limit each kind of data separately:** `gc.max_size` for the shared store, `target.max_size` for build folders and `gc.incremental_max_size` for incremental state. Their defaults are shares of the volume's size, which is too small on a dedicated volume.
  - **Don't set `gc.max_total_size`** where several builds run at once. `mbx` can't delete active builds, so once they use up the total, each sweep evicts the shared store, down to nothing if need be, and later builds repeat that work. To drop a total that was already applied, set it to `"none"`.
  - **`gc.min_free_size`** is the safety net. The other limits count files that share blocks more than once and can be exceeded between sweeps; this one checks the space really free. Below it, `mbx` deletes past the other limits: incremental state first, then build folders, then the shared store.
  - **`target.max_age`** removes builds that nothing has used for that long. Builds of deleted checkouts don't wait for it: `mbx` clears them in its next sweep, even with `cache_dir` on its own volume. The exceptions are checkouts on a different volume from the cache that were not built since `mbx` 2.6.0, or whose volume ID it can't read, such as a tmpfs `/tmp`. `mbx cache stats` keeps counting those as live after they are deleted.
  - **`1d` is meant for a small build volume.** It applies to live checkouts too: a managed target that no build has used for a day is removed, and the next build restores what it can from the cache. In targets still in use, and in `CARGO_TARGET_DIR` directories, it removes stale incremental state after about two days, plus unused build units where the filesystem records reads (APFS usually doesn't). Keep the 30-day default elsewhere.
  - **Don't set `target.evict_first` to worktree folders** when most builds happen in worktrees: it evicts active builds ahead of everything else.

  Bootstrap step 8 applies declared entries through `mbx settings set` so `mbx` itself handles validation, `0600` permissions, config-path resolution (including `$XDG_CONFIG_HOME`, on macOS too since 1.32; a Mac that exports it needs its existing `mbx/config.toml` moved there), and preserving unrelated local keys (`remote.token` is rejected here; use `remote.token_file` or `MBX_REMOTE_TOKEN`). Removing a key from `[data.mbx]` relinquishes it to local control (`mbx settings unset <key>` resets it). With `bootstrap = false`, run `mbx settings set` manually.

  **macOS dedicated APFS build volume (Time Machine snapshot isolation):** macOS Time Machine local snapshots are volume-wide on `/System/Volumes/Data`, so excluding `~/Library/Caches/mbx` does not stop snapshots from pinning deleted Rust cache churn. On macOS machines with heavy Rust builds, put `cache_dir` on a separate APFS volume with a hard quota and a root-only volume-wide exclusion (unmounted `/Volumes/<Name>` paths fail closed in `mbx` rather than falling back to Data):

  ```bash
  # 1. Create a bounded APFS volume in your startup APFS container (find container via `diskutil info /System/Volumes/Data`), exclude it from Time Machine, and turn off Spotlight:
  sudo diskutil apfs addVolume disk3 APFS BuildCache -quota 60GiB
  sudo tmutil addexclusion -v /Volumes/BuildCache
  touch /Volumes/BuildCache/.metadata_never_index
  sudo mdutil -i off /Volumes/BuildCache

  # 2. Declare [data.mbx] (above) via `chezmoi edit-config`, then run `chezmoi diff && chezmoi apply`.
  # 3. If migrating from ~/Library/Caches/mbx, clean old managed targets, links, and incremental state once builds are idle:
  MBX_CACHE_DIR="$HOME/Library/Caches/mbx" mbx clean --under "$HOME"

  # 4. Verify `mbx` health plus the macOS volume invariants `mbx doctor` does not cover:
  mbx doctor
  diskutil apfs list
  tmutil isexcluded /Volumes/BuildCache             # must start with [Excluded]
  diskutil apfs listSnapshots /Volumes/BuildCache   # expect 0 Time Machine snapshots
  mdutil -s /Volumes/BuildCache                     # must say indexing is disabled; recheck after a restart
  ```

  If Spotlight has already indexed the volume, `sudo mdutil -X /Volumes/BuildCache` deletes the index after `-i off`; "error removing" lines are harmless when it ends with a count of files removed. The index can reach several GiB and `du` cannot see it without root.

  To check that builds of deleted checkouts really go away, build in a throwaway worktree, delete the worktree, and confirm that `mbx cache stats` counts it as stale and `mbx gc --dry-run` selects its build. Clear a deleted checkout that still counts as live with `mbx cache remove <deleted checkout path>`, or leave it to `target.max_age`.
- **Shared Colima VM (macOS, opt-in)** starts at login under launchd on Macs that declare its size in `chezmoi.toml` (`chezmoi edit-config`):

  ```toml
  [data.colima]
      cpu = 6
      memory = 12 # GiB
  ```

  Without that section, a Mac gets no login job, VM defaults or agent instructions for Colima, even when Colima is installed. The sizes apply only when a VM is created. Removing the section leaves existing files in place; to stop using the job, run `launchctl bootout gui/$(id -u)/io.kelch.colima` and delete its plist.

  Before switching, wait for active builds to finish and stop any Homebrew service with `brew services stop colima`. With Colima and Docker installed, `chezmoi apply` loads the job in a GUI session. Later plist edits take effect at next login. If plain `docker` fails or hangs, check `docker --context colima ps` and `colima ssh -- uptime` for active work. Once idle, run `launchctl kickstart -k gui/$(id -u)/io.kelch.colima` and allow a minute. The job activates the default profile even after deletion.
- **Spark builds** require `~/Development/Personal/home-lab/kubeconfig`. With it, apply registers the remote Buildx builder `spark` (`tools`) and SSH host `spark-nix` (`git`). Run Talos kernel, CUDA and other large arm64 builds one at a time with `KUBECONFIG=~/Development/Personal/home-lab/kubeconfig docker buildx build --builder spark ...`. The SSH host sets its own kubeconfig for Nix builds.
- **Shared hidden display (`~/.local/bin/hidden-display`, macOS only):** compiled from `~/.local/share/hidden-display/hidden-display.m` by bootstrap step 7 (or manually with `mkdir -p ~/.local/bin && clang -Wall -Wextra -fobjc-arc -framework Foundation -framework CoreGraphics ~/.local/share/hidden-display/hidden-display.m -o ~/.local/bin/hidden-display`). Keeps one per-user virtual display alive across GUI test runs (`hidden-display ensure|status|stop`); the `gui-testing` skill documents when and how agents use it.
- **macOS Time Machine exclusions & daily SQLite backups (`~/.config/timemachine/exclusions.toml`, `~/.local/bin/tm-exclusions`, `~/.local/bin/backup-sqlite-dbs.sh`, `~/Library/LaunchAgents/io.kelch.sqlite-daily-backup.plist`):** tracks documented Time Machine exclusions (`status`/`list`/`apply`/`audit`/`sizes`) and runs daily `zstd`-compressed SQLite backups into `~/Backups/sqlite-daily/` (newest 7 archives per database retained). See the [macOS backups guide](macos-backups.md) for setup and auditing.

## Extending the repo

1. Add the deployable file under `home/` using chezmoi's source naming, or run `chezmoi add` on its installed path.
2. Add its target path to the owning module in `home/.chezmoidata.toml`. Include the directory and `/**` for a whole directory.
3. Add OS ownership there if it is platform-specific. Use a merge template when the application owns unrelated settings in the same file.
4. Put reusable template fragments under `.chezmoitemplates/`, bootstrap scripts under `.chezmoiscripts/`, and tests/tooling outside `home/`.
5. Run the profile tests and review the rendered diff.

The opt-in `desktop` module owns only `input.lua` and `looknfeel.lua`. Main imports, bindings, monitors, and the rest of the desktop remain local. Keep packaged `/usr/share/omarchy` files and generated theme state out of this repo.

## Existing installations

Most files keep their deployed paths when their sources move into `home/`. Git changes ownership: the former fully managed `~/.gitconfig` becomes a machine-owned file with a managed include. Mise also changes from replacement to a merge.

After pulling this branch, run `chezmoi init` once to populate profile/module data, then inspect `chezmoi diff`. Init rewrites `chezmoi.toml` from the template, dropping anything outside `[data]` such as an `[edit]` command; set `$VISUAL`/`$EDITOR` instead. To choose the profile non-interactively, match the prompt text rather than the key: `chezmoi init --promptString "Configuration profile (standalone/omarchy)=standalone"`. Before the first apply, back up `~/.gitconfig` and remove settings previously supplied by this repo (identity, signing, init/push defaults, and Windows core preferences). Keep credential helpers and machine-specific conditional includes. The managed include supplies those personal preferences from now on. Otherwise old settings can remain active after their declarations are removed from the repo or override the new included defaults.

With `sshAgent = "1password"`, the `git` module appends a bounded `Host *` block that sets 1Password's `IdentityAgent`. Remove any hand-written equivalent from `~/.ssh/config` first. A duplicate still works, but it keeps 1Password active after switching to `sshAgent = "system"`.

The moved skill tests and theme generator are no longer deployed. Existing copies may be removed manually after checking for local modifications: `~/.agents/skills/t3-thread-search/tests/test_t3_thread_search.py`, `test_t3_thread_status.py` in the same directory, and `~/.config/t3code/themes/build-onedark-theme.mjs`.

macOS and Windows default to `standalone`, retaining the earlier shell and appearance setup. chezmoi tracks `run_onchange_` scripts by name, so the move under `.chezmoiscripts/` runs every enabled bootstrap script once more on the first apply, even where its content is unchanged. Expect `brew bundle` to upgrade outdated packages and the keychain seed to ask 1Password for access; existing gh extensions are preserved.
