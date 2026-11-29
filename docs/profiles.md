# Profiles and ownership

A profile supplies module defaults on initialization. Every resulting switch is saved in the machine's chezmoi config, including both `true` and `false`. Later changes to a profile's defaults do not reset those machine choices; newly introduced modules receive their profile defaults on reinitialization.

| Module | Owns | Standalone | Omarchy |
| --- | --- | --- | --- |
| `desktop` | Personal Hyprland input/appearance overrides (Omarchy only) | Off | Off |
| `git` | Personal Git include, its include block, and a bounded 1Password block in SSH config (the `git` module owns both) | On | On |
| `agents` | Shared instructions/skills and the OpenCode Go provider invariant | On | On |
| `tools` | mise harnesses, gh, uv, `mbx` Cargo wrapper and optional per-machine `mbx` config (except Intel macOS), updater environment, harness update task; on macOS, `hidden-display` and `mbx-build-volume` helpers | On | On |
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

An optional `[data.mbx]` table lets a machine declare per-machine `mbx` settings (`cacheDir`, `maxTotalSize`, and optionally `minFreeSize`, which also accepts `"none"` to disable the free-space floor) without using environment overrides. Omit `[data.mbx]` to keep `mbx`'s native per-OS defaults untouched. When present, `[data.mbx]` survives `chezmoi init` and is validated on every init and apply. On Linux and Windows, validation rejects a custom `$XDG_CONFIG_HOME` or `%APPDATA%` that would point `mbx` away from the managed config file.

## Bootstrap

`bootstrap = true` enables the existing ordered scripts, gated by their modules and OS:

1. Install Homebrew/WinGet packages (`packages`) and missing Ghidra packages on macOS (`tools-re`; no Linux package provisioning).
2. Install missing mise tools and refresh shims/command wrappers (`tools`). This does not upgrade existing versions.
3. Seed the macOS keychain token (`tools`; requires 1Password CLI access).
4. Select Fish as the macOS login shell (`shell`; may require sudo).
5. Remove legacy RTK hooks, global tool requests, and installations (`agents`; macOS/Windows only).
6. Install `github/gh-stack` if missing (`tools`), pinned to v0.2.0.
7. Build and install `~/.local/bin/hidden-display` from `~/.local/share/hidden-display/hidden-display.m` (`tools`; macOS only, requires Xcode Command Line Tools).
8. Run a read-only, non-blocking build-volume drift check via `~/.local/bin/mbx-build-volume check --quiet-ok` (`tools`; Apple Silicon macOS only when `[data.mbx].cacheDir` points under `/Volumes/<Name>`). Never prompts for `sudo` or modifies disk/Time Machine state.

Set `bootstrap = false` to apply only configuration. `chezmoi apply --exclude scripts` also skips scripts for one invocation. Bootstrap scripts use `run_onchange_`; they run when their rendered contents change, rather than on every apply.

GitHub extension installation reports problems and lets apply continue. After fixing the problem, retry with:

```bash
mise exec -- gh extension install github/gh-stack --pin v0.2.0
```

Existing gh-stack installations are preserved. Updating an existing installation/pin is a separate manual action.

## Merge boundaries

Git reads Omarchy's `~/.config/git/config` before `~/.gitconfig`. A bounded include block at the beginning of `~/.gitconfig` loads `~/.config/git/dotfiles.gitconfig`. It overrides lower-priority XDG defaults; explicit machine settings and conditional includes later in `~/.gitconfig` keep their higher precedence. Existing credential helpers, conditional includes, and unrelated settings remain in place. Edit personal settings through the managed include; leave credential helpers and machine-specific preferences in the existing Git config. The include does not append another Windows credential helper.

The mise `modify_` template owns the declared shared keys, not the complete file. It preserves unrelated tools, settings, environment entries, and tasks. For a managed tool table it updates the version while retaining machine options such as `os`, `virtualenv`, and install environment. Alias migration carries those options to the selected tool name. Omarchy uses its stock `gh` and `opencode` keys so the user config overrides the system entries. Standalone uses pinned `aqua:cli/cli` and explicit `npm:@opencode/cli`. Both profiles use the `antigravity-cli` registry key and run the CLI as `agy`. Alias migration removes alternate declarations and leaves installed copies available for manual cleanup after checking command resolution.

On a change, the merge serializes TOML and removes comments. Once compliant, the original file is kept byte-for-byte. `upgrade.auto_prune = false` is enforced on every profile to keep upgrades from deleting directories used by running processes. Both profiles set `minimum_release_age = "0s"` in the global mise configuration, replacing any previous value for that setting. `harness:update` explicitly requests immediate upgrades for the harnesses.

OpenCode's merge rule enables `opencode-go` when there is an allowlist and removes it from a denylist. Existing `opencode.json` and `opencode.jsonc` are both supported; missing files are left missing, so apply does not add a second global config. Local providers and default models stay local. A changed JSONC file is normalized to JSON; an already-compliant file keeps its comments. Connect providers once per machine; credentials are never in the repo.

`mbx`'s global `config.toml` (`~/Library/Application Support/mbx/config.toml` on Apple Silicon macOS, `~/.config/mbx/config.toml` on Linux, `%APPDATA%\mbx\config.toml` on Windows) is managed only when `tools` is enabled and `[data.mbx]` sets at least one key (`cacheDir`, `maxTotalSize`, or `minFreeSize`). Machines without `[data.mbx]` never get a config file created and keep `mbx`'s native defaults. When managed, the `modify_private_` template owns only the declared keys (`cache_dir`, `gc.max_total_size`, `gc.min_free_size`), keeps `0600` file permissions matching `mbx settings set`, preserves unrelated settings written by `mbx settings set`, keeps original bytes and comments once compliant, and preserves macOS's `0700` permissions on `~/Library` and `~/Library/Application Support`. On a change, TOML serialization drops comments; subsequent `mbx settings set` calls on unrelated keys leave `chezmoi diff` clean.

Antigravity, Claude, Codex, and Pi render the shared working agreements into their own global instructions (`~/.gemini/AGENTS.md` for Antigravity, which T3 Code also mirrors into each Antigravity instance profile). Grok has no file here; it reads `~/.claude/CLAUDE.md` through its Claude compatibility, so it also gets the Claude-only sections. Skills have one copy in `~/.agents/skills` and relative links for Antigravity (`~/.gemini/config/skills`), Claude, Codex, and Pi. `gh-stack` is GitHub's own skill, downloaded at the commit of the extension release pinned in `.chezmoidata.toml`. Skill directories are additive: Omarchy's existing skill links and Codex's built-in `.system` directory remain in place. Agent settings, credentials, sessions, Antigravity plugins/MCP config, Pi model definitions, and OpenCode local providers remain machine-owned. The exception is the home-lab Sparks: `~/.pi/agent/extensions/spark.ts` lists whichever model they serve and registers nothing when they are unreachable.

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

## Extra tools (`mbx` and `hidden-display`)

The `tools` module also deploys two helpers alongside the core harnesses:

- **Mr. Boxington (`~/.config/mise/conf.d/mbx.toml`):** deployed on Apple Silicon macOS, Linux, and Windows (skipped on Intel macOS, where `mr-boxington` has no release binary). Pins `mr-boxington` in `.chezmoidata.toml`, uses `mbx`'s native per-OS cache directory (`~/Library/Caches/mbx`, `~/.cache/mbx`, `%LOCALAPPDATA%\mbx`) by default, and adds a `[wrappers.cargo]` command wrapper (`MBX_CARGO_SHIM_MODE=1`) so plain `cargo` runs share cached compilations and copy-on-write outputs on APFS, Btrfs, XFS, or ReFS Dev Drive (hard links on ext4; copies on plain NTFS; managed `target` symlinks on Windows use Developer Mode). Per-machine cache paths and budgets are opted into declaratively via `[data.mbx]` in `chezmoi.toml` (which merges into `mbx`'s own `config.toml` so non-mise callers such as `rust-analyzer` see the same values without env-var overrides); machines without `[data.mbx]` keep `mbx`'s native defaults. Projects that set `CARGO_TARGET_DIR`, `--target-dir`, or `build.target-dir` keep their own target directory; `build.build-dir` is also left intact (with the check lane disabled). Bypass `mbx` for one command with `MBX_DISABLE=1 cargo ...` (or `$env:MBX_DISABLE="1"; try { cargo ... } finally { Remove-Item Env:MBX_DISABLE }` in PowerShell). After enabling or updating without bootstrap, run `mise install && mise reshim`.
- **Dedicated macOS APFS build volume (`~/.local/bin/mbx-build-volume` and `~/.local/share/mbx/cargo-guard`, Apple Silicon macOS only):** on macOS, placing `mbx` on a separate quota-capped APFS volume excluded volume-wide from Time Machine keeps deleted Rust build artifacts from staying pinned in local APFS snapshots on the Data volume. Path-level exclusions do not prevent local snapshots; volume-wide `sudo tmutil addexclusion -v <volume>` is required.
  1. Preview or run idempotent volume creation and volume-wide exclusion interactively (never during `chezmoi apply`): `mbx-build-volume setup --volume-name BuildCache --quota 60GiB` (add `--apply` to execute pending `diskutil apfs addVolume` / `diskutil mount` / `sudo tmutil addexclusion -v` steps, verifying the APFS device, mount point, quota, exclusion, and writability; `mbx` settings are configured next).
  2. Declare the volume and budget under `[data.mbx]` with `chezmoi edit-config`, then run `chezmoi diff && chezmoi apply`:

     ```toml
     [data.mbx]
         cacheDir = "/Volumes/BuildCache/mbx"
         maxTotalSize = "40GiB"
     ```

     Use the canonical `/Volumes/<Name>/...` spelling on macOS. Keep `maxTotalSize` comfortably below the volume quota with headroom for `gc.min_free_size` (which defaults to 10% of the volume, 5–50 GiB, or `"none"` to disable the floor); if free space stays below the floor, `mbx` GC can prune the cache to empty.
  3. After changing `cache_dir` on a machine with existing checkouts, migrate stale managed `target` symlinks when builds are idle: `mbx-build-volume migrate-targets <workspace-roots...>` (dry-run by default; add `--apply` to remove dangling symlinks pointing into the old cache, which `mbx` 1.30.0 otherwise leaves in place and causes Cargo to fail with `Not a directory`; live links whose old target directory still exists are moved by `mbx` on the next build with a cold rebuild).
  4. Verify read-only at any time with `mbx-build-volume check` (confirms the volume is mounted as APFS, volume-wide `[Excluded]`, zero Time Machine snapshots on the volume, effective `cache_dir` and `gc.max_total_size`, and budget below quota with free-space floor headroom). If older Time Machine snapshots exist on the volume from before exclusion, delete them by UUID via `sudo diskutil apfs deleteSnapshot <diskNsN> -uuid <uuid> -wait` and confirm no new snapshots appear after the next Time Machine backup.
  5. **Missing-volume behavior:** when `cache_dir` points under an unmounted `/Volumes/<Name>`, `mbx` 1.30.0 does not fall back to the Data volume, but fails with a misleading `Permission denied (os error 13)` on `/Volumes`—and if a plain non-mount directory existed at `/Volumes/<Name>`, `mbx` would write onto the snapshotted Data volume. When `[data.mbx].cacheDir` starts with `/Volumes/`, `[wrappers.cargo]` routes through `~/.local/share/mbx/cargo-guard`, which queries `mbx settings get` to confirm `cache_dir` stays on the declared build volume, checks that `/Volumes/<Name>` exists as a separate mounted filesystem (`st_dev` differs from `/Volumes`), and checks that the resolved nearest existing ancestor of both `cache_dir` and the effective managed target root (`target.root` or `<cache_dir>/targets`) stays on that mounted volume before invoking `mbx`. It fails fast with an explicit mount/drift error while passing through `MBX_DISABLE` and non-building queries (`--version`, `help`, `metadata`, `tree`, `report`, `clean`, `fmt`, `<subcmd> --help`, `install --list`, and global options like `--color` and `--directory`).
- **Shared hidden display (`~/.local/bin/hidden-display`, macOS only):** compiled from `~/.local/share/hidden-display/hidden-display.m` by bootstrap step 7 (or manually with `mkdir -p ~/.local/bin && clang -Wall -Wextra -fobjc-arc -framework Foundation -framework CoreGraphics ~/.local/share/hidden-display/hidden-display.m -o ~/.local/bin/hidden-display`). Keeps one per-user virtual display alive across GUI test runs (`hidden-display ensure|status|stop`); the `gui-testing` skill documents when and how agents use it.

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
