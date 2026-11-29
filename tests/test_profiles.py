"""Exercise real chezmoi renders/applies without touching the user's home."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHEZMOI = os.environ.get("CHEZMOI") or shutil.which("chezmoi")
DEFAULTS = tomllib.loads((ROOT / "home/.chezmoidata.toml").read_text())["dotfiles"]["profiles"]
MODULES = tuple(DEFAULTS["standalone"])


class Profiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CHEZMOI:
            raise RuntimeError("chezmoi is required; install it or set CHEZMOI to its executable")
        # Share downloaded externals across tests.
        cls.cache = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.cache.cleanup)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.config = self.base / "chezmoi.toml"
        self.platform = "linux"
        self.arch = None

    def configure(self, profile="omarchy", *, bootstrap=False, mbx=None, **overrides):
        data = dict(profile=profile, name="Test User", email="test@example.com",
                    signingMethod="none", signingKey="", sshAgent="system",
                    bootstrap=bootstrap)
        modules = dict(DEFAULTS[profile])
        modules.update(overrides.pop("modules", {}))
        data.update(overrides)
        text = "[data]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in data.items())
        text += "[data.modules]\n" + "".join(f"{k} = {str(v).lower()}\n" for k, v in modules.items())
        if mbx is not None:
            text += "[data.mbx]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in mbx.items())
        self.config.write_text(text)

    def chezmoi(self, *args, check=True, env=None):
        chezmoi_data = {"os": self.platform}
        if self.arch is not None:
            chezmoi_data["arch"] = self.arch
        override = json.dumps({"chezmoi": chezmoi_data})
        result = subprocess.run(
            [CHEZMOI, "-S", str(ROOT), "-D", str(self.home), "-c", str(self.config),
             "--persistent-state", str(self.base / "state.boltdb"),
             "--cache", self.cache.name, "--no-tty", "--override-data", override, *args],
            text=True, capture_output=True, env=env,
        )
        if check and result.returncode:
            self.fail(f"chezmoi {' '.join(args)} failed:\n{result.stderr}\n{result.stdout}")
        return result

    def seed(self, target, text):
        p = self.home / target
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def apply(self):
        self.chezmoi("apply", "--exclude", "scripts", "--force")

    def test_retired_t3_status_cleanup_is_scoped_to_agents(self):
        template = (ROOT / "home/.chezmoiremove").read_text()
        target = ".agents/skills/t3-thread-search/scripts/t3-thread-status"
        for enabled in (False, True):
            with self.subTest(agents=enabled):
                self.configure(modules={"agents": enabled})
                rendered = self.chezmoi("execute-template", template).stdout.splitlines()
                self.assertEqual(target in rendered, enabled)

    def test_omarchy_preserves_system_owned_files_and_tools(self):
        self.configure()
        stock = [".bashrc", ".bash_profile", ".profile", ".config/starship.toml",
                 ".config/ghostty/config", ".config/hypr/hyprland.lua",
                 ".config/fish/config.fish", ".vscode/settings.json"]
        for target in stock:
            self.seed(target, "stock config\n")
        mise = self.seed(".config/mise/config.toml", '''# local tools
[tools]
node = "26.8.2"
ruby = "3.4"
agy = "latest"
"aqua:cli/cli" = "2.101.0"
"npm:@opencode/cli" = "latest"
[env]
LOCAL = "keep"
[settings]
minimum_release_age = "24h"
jobs = 3
[settings.upgrade]
auto_prune = false
[tasks.local]
run = "echo keep"
''')
        for tool_dir in [".agents/skills", ".codex/skills", ".claude/skills", ".gemini/config/skills", ".pi/agent/skills"]:
            p = self.home / tool_dir / "omarchy"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.symlink_to("/usr/share/omarchy/default/agents/skills/omarchy")
        self.apply()
        for target in stock:
            self.assertEqual((self.home / target).read_text(), "stock config\n")
        config = tomllib.loads(mise.read_text())
        self.assertEqual(config["tools"]["node"], "26.8.2")
        self.assertEqual(config["tools"]["ruby"], "3.4")
        self.assertEqual(config["tools"]["gh"], "latest")
        self.assertNotIn("aqua:cli/cli", config["tools"])
        self.assertNotIn("npm:@opencode/cli", config["tools"])
        self.assertEqual(config["tools"]["antigravity-cli"], "latest")
        self.assertNotIn("agy", config["tools"])
        self.assertEqual(config["env"]["AGY_CLI_DISABLE_AUTO_UPDATE"], "true")
        self.assertEqual(config["env"]["LOCAL"], "keep")
        self.assertEqual(config["settings"]["minimum_release_age"], "0s")
        self.assertEqual(config["settings"]["jobs"], 3)
        self.assertFalse(config["settings"]["upgrade"]["auto_prune"])
        self.assertEqual(config["tasks"]["local"]["run"], "echo keep")
        self.assertEqual(config["tasks"]["harness:update"]["env"]["MISE_MINIMUM_RELEASE_AGE"], "0")
        upgrades = config["tasks"]["harness:update"]["run"].split()[2:]
        self.assertIn("antigravity-cli", upgrades)
        self.assertNotIn("agy", upgrades)
        for harness in [".claude/skills", ".codex/skills", ".gemini/config/skills", ".pi/agent/skills"]:
            self.assertTrue((self.home / harness / "omarchy").is_symlink())
            for skill in ["pr-monitor", "gh-stack"]:
                self.assertEqual((self.home / harness / skill).resolve(),
                                 self.home / ".agents/skills" / skill)
        self.assertTrue((self.home / ".agents/skills/gh-stack/SKILL.md").is_file())
        first = mise.read_bytes()
        self.apply()
        self.assertEqual(mise.read_bytes(), first)
        self.chezmoi("verify", "--exclude", "scripts")

    def test_mise_retains_tool_options_when_updating_versions_and_aliases(self):
        self.configure(modules={"runtimes": True})
        p = self.seed(".config/mise/config.toml", '''
[tools.gh]
version = "2.80.0"
os = ["linux"]
[tools."aqua:cli/cli"]
version = "2.101.0"
install_env = { CUSTOM = "keep" }
[tools.agy]
version = "1.5.14"
install_env = { CUSTOM = "keep" }
[tools.antigravity-cli]
version = "1.5.15"
os = ["linux"]
[tools.python]
version = "3.11.9"
virtualenv = "/custom/venv"
[tools."npm:@opencode/cli"]
version = "latest"
extra_bins = ["opencode2"]
''')
        self.apply()
        tools = tomllib.loads(p.read_text())["tools"]
        self.assertEqual(tools["gh"]["version"], "latest")
        self.assertEqual(tools["gh"]["os"], ["linux"])
        self.assertEqual(tools["gh"]["install_env"], {"CUSTOM": "keep"})
        antigravity = {"version": "latest", "os": ["linux"], "install_env": {"CUSTOM": "keep"}}
        self.assertEqual(tools["antigravity-cli"], antigravity)
        self.assertNotIn("agy", tools)
        self.assertEqual(tools["python"], {"version": "3.12", "virtualenv": "/custom/venv"})
        self.assertEqual(tools["opencode"]["extra_bins"], ["opencode2"])
        first = p.read_bytes()
        self.apply()
        self.assertEqual(p.read_bytes(), first)

    def test_mise_keeps_comments_when_already_compliant(self):
        self.configure()
        self.apply()
        p = self.home / ".config/mise/config.toml"
        p.write_text("# personal comment\n" + p.read_text())
        text = p.read_bytes()
        self.apply()
        self.assertEqual(p.read_bytes(), text)

    def test_tools_re_is_off_by_default(self):
        for profile in DEFAULTS:
            with self.subTest(profile=profile):
                self.assertFalse(DEFAULTS[profile]["tools-re"])
                self.configure(profile)
                managed = self.chezmoi("managed").stdout
                self.assertNotIn("reverse-engineer-anything", managed)
                body = self.chezmoi("cat", str(self.home / ".config/mise/config.toml")).stdout
                config = tomllib.loads(body)
                self.assertNotIn("npm:rea-agents", config["tools"])
                external = self.chezmoi("execute-template", "-f", str(ROOT / "home/.chezmoiexternal.toml")).stdout
                self.assertNotIn("rea-agents", external)

    def test_tools_re_opt_in_and_opt_out_preserve_local_state(self):
        self.configure(modules={"tools-re": True})
        mise = self.seed(".config/mise/config.toml", '[tools]\nnode = "24.22.1"\nruby = "3.4"\n')
        local = self.seed(".codex/config.toml", '[mcp_servers.local]\ncommand = "local-server"\n')
        original = local.read_bytes()
        self.apply()
        config = tomllib.loads(mise.read_text())
        pin = tomllib.loads((ROOT / "home/.chezmoidata.toml").read_text())["dotfiles"]["pins"]["rea"]
        self.assertEqual(config["tools"]["npm:rea-agents"]["version"], pin)
        self.assertEqual(config["tools"]["node"], "24.22.1")
        self.assertEqual(config["tools"]["ruby"], "3.4")
        skill = self.home / ".agents/skills/reverse-engineer-anything"
        source = ROOT / "home/dot_agents/skills/reverse-engineer-anything"
        self.assertEqual((skill / "SKILL.md").read_bytes(), (source / "SKILL.md").read_bytes())
        self.assertTrue((skill / "references/native-and-artifacts.md").is_file())
        for harness in [".claude/skills", ".codex/skills", ".gemini/config/skills", ".pi/agent/skills"]:
            self.assertEqual((self.home / harness / skill.name).resolve(), skill.resolve())
        self.assertEqual(local.read_bytes(), original)
        first = mise.read_bytes()
        self.apply()
        self.assertEqual(mise.read_bytes(), first)
        self.chezmoi("verify", "--exclude", "scripts")
        self.configure()
        self.apply()
        self.assertNotIn("reverse-engineer-anything", self.chezmoi("managed").stdout)
        self.assertEqual(mise.read_bytes(), first)
        self.assertTrue((skill / "SKILL.md").is_file())
        self.assertEqual(local.read_bytes(), original)

    def test_tools_re_native_provisioning_is_scoped_to_macos_and_opt_in(self):
        script = ROOT / "home/.chezmoiscripts/run_onchange_after_01-install-re-tools-darwin.sh.tmpl"
        target = ".config/reverse-engineering/Brewfile"
        for platform in ["darwin", "linux", "windows"]:
            for enabled in [False, True]:
                for bootstrap in [False, True]:
                    with self.subTest(platform=platform, enabled=enabled, bootstrap=bootstrap):
                        self.platform = platform
                        self.configure("standalone", bootstrap=bootstrap,
                                       modules={"tools-re": enabled, "packages": False})
                        managed = self.chezmoi("managed").stdout.splitlines()
                        self.assertEqual(target in managed, enabled and platform == "darwin")
                        body = self.chezmoi("execute-template", "-f", str(script)).stdout
                        self.assertEqual(bool(body.strip()), enabled and bootstrap and platform == "darwin")
                        if body.strip():
                            # Execute against a recording brew, never the machine's package manager.
                            binary = self.base / "bin"
                            binary.mkdir(exist_ok=True)
                            calls = self.base / "brew-calls.json"
                            brew = binary / "brew"
                            brew.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                                            "with open(os.environ['BREW_CALLS'], 'w') as f:\n"
                                            "    json.dump(sys.argv[1:], f)\n")
                            brew.chmod(0o755)
                            env = dict(os.environ, HOME=str(self.home), BREW_CALLS=str(calls),
                                       PATH=str(binary) + os.pathsep + os.environ["PATH"])
                            result = subprocess.run(["bash"], input=body, text=True,
                                                    capture_output=True, env=env)
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual(json.loads(calls.read_text()),
                                             ["bundle", f"--file={self.home / target}", "--no-upgrade"])

    def test_tools_re_replaces_only_known_upstream_references(self):
        skill = ".agents/skills/reverse-engineer-anything"
        stale = self.seed(f"{skill}/references/connection-and-recovery.md", "old upstream setup\n")
        local = self.seed(f"{skill}/references/local-notes.md", "keep my notes\n")
        self.configure(modules={"tools-re": False})
        self.apply()
        self.assertTrue(stale.is_file())
        self.configure(modules={"tools-re": True, "agents": False})
        self.apply()
        self.assertTrue(stale.is_file())
        self.configure(modules={"tools-re": True})
        self.apply()
        self.assertFalse(stale.exists())
        self.assertEqual(local.read_text(), "keep my notes\n")
        self.assertTrue((self.home / skill / "references/native-and-artifacts.md").is_file())
        self.chezmoi("verify", "--exclude", "scripts")

    def test_tools_re_cli_can_be_used_without_agent_configuration(self):
        self.configure(modules={"tools-re": True, "agents": False})
        self.apply()
        config = tomllib.loads((self.home / ".config/mise/config.toml").read_text())
        self.assertIn("npm:rea-agents", config["tools"])
        self.assertFalse((self.home / ".agents").exists())
        self.assertFalse((self.home / ".codex").exists())
        self.assertFalse((self.home / ".gemini").exists())
        external = self.chezmoi("execute-template", "-f", str(ROOT / "home/.chezmoiexternal.toml")).stdout
        self.assertNotIn("rea-agents", external)

    def test_tools_re_requires_tools(self):
        self.configure("standalone", modules={"tools-re": True, "tools": False, "runtimes": False})
        for args in [("init",), ("managed",)]:
            result = self.chezmoi(*args, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("tools-re module requires the tools module", result.stderr)

    def test_tools_re_choice_survives_init(self):
        self.configure("standalone", modules={"tools-re": True})
        self.chezmoi("init")
        data = tomllib.loads(self.config.read_text())["data"]
        self.assertTrue(data["modules"]["tools-re"])

    def test_standalone_platforms_and_bootstrap_render(self):
        for platform in ["linux", "darwin", "windows"]:
            with self.subTest(platform=platform):
                self.platform = platform
                self.configure("standalone", bootstrap=True, modules={"tools-re": True})
                mise = self.seed(".config/mise/config.toml", '''[tools]
agy = "latest"
[settings]
minimum_release_age = "24h"
''')
                managed = self.chezmoi("managed").stdout.splitlines()
                self.assertIn(".config/starship.toml", managed)
                self.assertIn(".gemini/AGENTS.md", managed)
                self.assertIn(".gemini/config/skills/pr-monitor", managed)
                self.assertIn(".gemini/config/skills/reverse-engineer-anything", managed)
                self.assertFalse(any("/tests/" in target for target in managed))
                self.assertFalse(any("build-onedark-theme" in target for target in managed))
                self.assertEqual(".bashrc" in managed, platform != "windows")
                self.assertEqual(".config/iterm2/com.googlecode.iterm2.plist" in managed, platform == "darwin")
                self.assertEqual("Documents/PowerShell/profile.ps1" in managed, platform == "windows")
                body = self.chezmoi("cat", str(mise)).stdout
                config = tomllib.loads(body)
                self.assertEqual(config["tools"]["node"], "lts")
                self.assertEqual(config["tools"]["python"], "3.12")
                self.assertEqual(config["tools"]["aqua:cli/cli"], "2.101.0")
                self.assertEqual(config["tools"]["antigravity-cli"], "latest")
                self.assertNotIn("agy", config["tools"])
                upgrades = config["tasks"]["harness:update"]["run"].split()[2:]
                self.assertIn("antigravity-cli", upgrades)
                self.assertNotIn("agy", upgrades)
                self.assertIn("npm:rea-agents", config["tools"])
                self.assertEqual(config["settings"]["minimum_release_age"], "0s")
                for script in sorted((ROOT / "home/.chezmoiscripts").glob("run*.sh.tmpl")):
                    result = self.chezmoi("execute-template", "-f", str(script)).stdout
                    syntax = subprocess.run(["bash", "-n"], input=result, text=True, capture_output=True)
                    self.assertEqual(syntax.returncode, 0, syntax.stderr)
                script = ROOT / "home/.chezmoiscripts/run_onchange_after_02-install-mise-tools.ps1.tmpl"
                ps1 = self.chezmoi("execute-template", "-f", str(script)).stdout
                self.assertEqual(bool(ps1.strip()), platform == "windows")

    def test_disabled_modules_and_bootstrap(self):
        self.configure(modules={m: False for m in MODULES})
        self.apply()
        for target in [".gitconfig", ".codex/AGENTS.md", ".gemini/AGENTS.md", ".config/mise/config.toml"]:
            self.assertFalse((self.home / target).exists())
        for script in sorted((ROOT / "home/.chezmoiscripts").glob("run*.tmpl")):
            self.assertFalse(self.chezmoi("execute-template", "-f", str(script)).stdout.strip())
        self.chezmoi("init")
        data = tomllib.loads(self.config.read_text())["data"]
        self.assertTrue(all(v is False for v in data["modules"].values()))
        self.assertFalse(data["bootstrap"])
        managed = self.chezmoi("managed", "--exclude", "scripts").stdout.splitlines()
        self.assertEqual(managed, [])

    def test_invalid_module_combinations_fail_initialization(self):
        self.configure(modules={"runtimes": True, "tools": False})
        result = self.chezmoi("init", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("runtimes module requires", result.stderr)
        result = self.chezmoi("managed", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("runtimes module requires", result.stderr)
        self.configure("standalone", modules={"desktop": True})
        result = self.chezmoi("init", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("desktop module requires", result.stderr)
        result = self.chezmoi("managed", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("desktop module requires", result.stderr)

    def test_unknown_module_names_fail_instead_of_silently_ignoring_opt_outs(self):
        self.configure(modules={"terminals": False})
        for args in [("init",), ("managed",)]:
            result = self.chezmoi(*args, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Unknown module "terminals"', result.stderr)

    def test_profile_defaults_and_existing_identity_survive_init(self):
        for profile in ["omarchy", "standalone"]:
            with self.subTest(profile=profile):
                self.config.write_text(f'''[data]
profile = "{profile}"
email = "existing@example.com"
signingMethod = "none"
''')
                self.chezmoi("init")
                data = tomllib.loads(self.config.read_text())["data"]
                self.assertEqual(data["email"], "existing@example.com")
                self.assertEqual(data["modules"]["shell"], profile == "standalone")
                self.assertEqual(data["modules"]["runtimes"], profile == "standalone")
                self.assertTrue(data["modules"]["agents"])
                self.assertFalse(data["modules"]["tools-re"])

    def test_owned_blocks_survive_external_crlf_rewrites(self):
        self.configure(sshAgent="1password")
        self.apply()
        for target in [".gitconfig", ".ssh/config"]:
            p = self.home / target
            p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
        self.apply()
        self.assertEqual((self.home / ".gitconfig").read_text().count("# BEGIN dotfiles:"), 1)
        self.assertEqual((self.home / ".ssh/config").read_text().count("# BEGIN dotfiles:"), 1)
        self.configure(sshAgent="system")
        self.apply()
        ssh_config = self.home / ".ssh/config"
        self.assertFalse(ssh_config.exists())

    def test_init_does_not_pin_an_editor(self):
        self.configure()
        self.chezmoi("init")
        self.assertNotIn("edit", tomllib.loads(self.config.read_text()))

    def test_preinit_config_has_an_actionable_error(self):
        self.config.write_text('[data]\nprofile = "omarchy"\n')
        result = self.chezmoi("managed", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Run chezmoi init", result.stderr)

    def test_ssh_agent_merge_idempotence_and_opt_out(self):
        self.configure(sshAgent="1password")
        original = "Host github.com\n    User git\n    IdentityFile ~/.ssh/custom\n"
        p = self.seed(".ssh/config", original)
        self.apply()
        text = p.read_text()
        self.assertTrue(text.startswith(original))
        self.assertIn('IdentityAgent "~/.1password/agent.sock"', text)
        parsed = subprocess.run(["ssh", "-G", "-F", str(p), "github.com"], text=True, capture_output=True)
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertIn("user git\n", parsed.stdout)
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        self.apply()
        self.assertEqual(p.read_text(), text)
        self.configure(sshAgent="system")
        self.apply()
        self.assertEqual(p.read_text(), original)

    def test_opencode_uses_existing_json_without_creating_jsonc(self):
        self.configure()
        original = '{"theme":"omarchy","autoupdate":false}\n'
        p = self.seed(".config/opencode/opencode.json", original)
        self.apply()
        self.assertEqual(p.read_text(), original)
        self.assertFalse((self.home / ".config/opencode/opencode.jsonc").exists())
        p.write_text('{"enabled_providers":["custom"],"theme":"omarchy"}')
        self.apply()
        data = json.loads(p.read_text())
        self.assertEqual(data["enabled_providers"], ["custom", "opencode-go"])
        self.assertEqual(data["theme"], "omarchy")
        self.assertFalse((self.home / ".config/opencode/opencode.jsonc").exists())

    def test_opencode_non_array_provider_fields_do_not_abort_apply(self):
        self.configure()
        for value in [None, "custom"]:
            original = json.dumps({"enabled_providers": value, "disabled_providers": value, "model": "custom/mine"})
            p = self.seed(".config/opencode/opencode.jsonc", original)
            self.apply()
            self.assertEqual(p.read_text(), original)
            self.assertTrue((self.home / ".gitconfig").exists())

    def test_agent_only_rtk_cleanup_skips_a_missing_mise(self):
        self.platform = "darwin"
        self.configure("standalone", bootstrap=True, modules={"tools": False, "runtimes": False})
        script = ROOT / "home/.chezmoiscripts/run_onchange_after_05-remove-rtk.sh.tmpl"
        rendered = self.chezmoi("execute-template", "-f", str(script)).stdout
        empty_path = self.base / "empty-bin"
        empty_path.mkdir()
        env = dict(os.environ, HOME=str(self.home), PATH=str(empty_path))
        result = subprocess.run([shutil.which("bash")], input=rendered, env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_bootstrap_scripts_run_after_their_configuration_is_written(self):
        self.configure("standalone", bootstrap=True)
        bins = self.base / "bin"
        bins.mkdir()
        trace = self.base / "trace"
        (bins / "mise").write_text('#!/bin/sh\n[ "$1" = install ] && test -f "$HOME/.config/mise/config.toml" && echo configured >> "$TRACE"\nexit 0\n')
        (bins / "gh").write_text("#!/bin/sh\nexit 1\n")
        for stub in bins.iterdir():
            stub.chmod(0o755)
        env = dict(os.environ, HOME=str(self.home), PATH=f"{bins}:/usr/bin:/bin", TRACE=str(trace))
        self.chezmoi("apply", "--force", env=env)
        self.assertEqual(trace.read_text(), "configured\n")

    def test_missing_module_choice_requests_reinitialization(self):
        self.configure()
        self.config.write_text(self.config.read_text().replace("runtimes = false\n", ""))
        result = self.chezmoi("managed", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("run chezmoi init", result.stderr)
        self.chezmoi("init")
        self.assertFalse(tomllib.loads(self.config.read_text())["data"]["modules"]["runtimes"])

    def test_rtk_cleanup_removes_global_request_before_uninstall(self):
        self.platform = "darwin"
        self.configure("standalone", bootstrap=True)
        script = ROOT / "home/.chezmoiscripts/run_onchange_after_05-remove-rtk.sh.tmpl"
        rendered = self.chezmoi("execute-template", "-f", str(script)).stdout
        bins = self.base / "bin"
        bins.mkdir()
        trace = self.base / "trace"
        rtk = bins / "rtk"
        rtk.write_text('#!/bin/sh\nprintf "rtk %s\\n" "$*" >> "$RTK_TRACE"\n')
        rtk.chmod(0o755)
        mise = bins / "mise"
        mise.write_text('#!/bin/sh\nprintf "mise %s\\n" "$*" >> "$RTK_TRACE"\nif [ "$1" = "where" ]; then\n [ "$RTK_PRESENT" = "yes" ] || exit 1\n printf "%s\\n" "$RTK_DIRECTORY"\nfi\n')
        mise.chmod(0o755)
        for present in ["yes", "no"]:
            with self.subTest(installed=present):
                trace.write_text("")
                env = dict(os.environ, HOME=str(self.home), PATH=f"{bins}:{os.environ['PATH']}", RTK_TRACE=str(trace), RTK_PRESENT=present, RTK_DIRECTORY=str(bins))
                subprocess.run(["bash"], input=rendered, env=env, text=True, capture_output=True, check=True)
                calls = trace.read_text().splitlines()
                self.assertIn("mise unuse --global --no-prune rtk", calls)
                if present == "yes":
                    self.assertLess(calls.index("mise unuse --global --no-prune rtk"), calls.index("mise uninstall --all rtk"))
                else:
                    self.assertNotIn("mise uninstall --all rtk", calls)

    def test_opencode_merge_keeps_local_providers_and_defaults(self):
        self.configure()
        p = self.seed(".config/opencode/opencode.jsonc", '''{
// local settings
"enabled_providers": ["custom"], "disabled_providers": ["opencode-go", "other"],
"provider": {"custom": {"name": "Private"}}, "model": "custom/mine"
}''')
        self.apply()
        data = json.loads(p.read_text())
        self.assertEqual(data["model"], "custom/mine")
        self.assertEqual(data["enabled_providers"], ["custom", "opencode-go"])
        self.assertEqual(data["disabled_providers"], ["other"])
        first = p.read_bytes()
        self.apply()
        self.assertEqual(p.read_bytes(), first)

    def test_desktop_is_opt_in_and_leaves_monitor_and_bootstrap_local(self):
        self.configure(modules={"desktop": True})
        main = self.seed(".config/hypr/hyprland.lua", "stock bootstrap\n")
        monitor = self.seed(".config/hypr/monitors.lua", "machine monitor\n")
        self.apply()
        self.assertEqual(main.read_text(), "stock bootstrap\n")
        self.assertEqual(monitor.read_text(), "machine monitor\n")
        input_lua = (self.home / ".config/hypr/input.lua").read_text()
        self.assertIn("natural_scroll = true", input_lua)
        self.assertIn('action = "workspace"', input_lua)
        self.assertIn("border_size = 1", (self.home / ".config/hypr/looknfeel.lua").read_text())
        self.configure(modules={"desktop": False})
        managed = self.chezmoi("managed").stdout
        self.assertNotIn(".config/hypr/input.lua", managed)

    def test_generated_python_caches_are_not_deployed(self):
        self.configure()
        managed = self.chezmoi("managed").stdout
        self.assertNotIn("__pycache__", managed)
        self.assertNotIn(".pyc", managed)

    def test_git_include_preserves_credentials(self):
        self.configure()
        original = '[credential "https://github.com"]\n    helper = !gh auth git-credential\n'
        p = self.seed(".gitconfig", original)
        self.apply()
        self.assertTrue(p.read_text().endswith(original))
        config = subprocess.run(["git", "config", "--includes", "--file", str(p), "--get", "user.email"], text=True, capture_output=True)
        self.assertEqual(config.stdout.strip(), "test@example.com")
        first = p.read_bytes()
        self.apply()
        self.assertEqual(p.read_bytes(), first)
        self.assertEqual(p.read_text().count("# BEGIN dotfiles: personal Git configuration"), 1)

    def test_windows_does_not_append_a_duplicate_credential_helper(self):
        self.platform = "windows"
        self.configure("standalone")
        p = self.seed(".gitconfig", '[credential]\n helper = manager\n')
        self.apply()
        helpers = subprocess.check_output(["git", "config", "--includes", "--file", str(p), "--get-all", "credential.helper"], text=True)
        self.assertEqual(helpers.splitlines(), ["manager"])

    def test_machine_git_identity_and_conditional_include_take_precedence(self):
        self.configure()
        corporate = self.base / "corporate.gitconfig"
        corporate.write_text('[user]\n email = work@example.com\n')
        work = self.base / "work"
        subprocess.run(["git", "init", str(work)], check=True, capture_output=True)
        self.seed(".gitconfig", f'[user]\n email = local@example.com\n[includeIf "gitdir:{work}/"]\n path = {corporate}\n')
        self.apply()
        env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"))
        identity = subprocess.check_output(["git", "-C", str(work), "config", "user.email"], env=env, text=True)
        self.assertEqual(identity.strip(), "work@example.com")
        identity = subprocess.check_output(["git", "config", "--global", "user.email"], env=env, text=True)
        self.assertEqual(identity.strip(), "local@example.com")

    def test_per_host_ssh_agent_takes_precedence_over_personal_default(self):
        self.configure(sshAgent="1password")
        p = self.seed(".ssh/config", 'Host isolated.example\n IdentityAgent none\n')
        self.apply()
        parsed = subprocess.check_output(["ssh", "-G", "-F", str(p), "isolated.example"], text=True, stderr=subprocess.DEVNULL)
        self.assertIn("identityagent none\n", parsed)
        parsed = subprocess.check_output(["ssh", "-G", "-F", str(p), "other.example"], text=True, stderr=subprocess.DEVNULL)
        self.assertIn("/.1password/agent.sock\n", parsed)

    def test_linux_signing_and_disabled_signing(self):
        self.configure(signingMethod="ssh", signingKey="ssh-ed25519 AAAATEST example")
        self.apply()
        p = self.home / ".config/git/dotfiles.gitconfig"
        config = subprocess.run(["git", "config", "--includes", "--file", str(self.home / ".gitconfig"), "--get", "user.signingkey"], text=True, capture_output=True)
        self.assertEqual(config.stdout.strip(), "ssh-ed25519 AAAATEST example")
        if Path("/opt/1Password/op-ssh-sign").exists():
            self.assertIn("program = /opt/1Password/op-ssh-sign", p.read_text())
        self.configure()
        self.apply()
        self.assertIn("gpgsign = false", p.read_text())

    def test_gui_testing_skill_is_deployed_to_all_harnesses(self):
        self.configure("standalone")
        self.apply()
        skill = self.home / ".agents/skills/gui-testing"
        self.assertTrue((skill / "SKILL.md").is_file())
        for harness in [".claude/skills", ".codex/skills", ".gemini/config/skills", ".pi/agent/skills"]:
            self.assertEqual((self.home / harness / "gui-testing").resolve(), skill.resolve())

    def test_antigravity_instructions_and_skills_preserve_local_state(self):
        self.configure("standalone")
        config_json = self.seed(".gemini/config/config.json", '{"plugins":{"swarm":{"enabled":true}}}\n')
        mcp_config = self.seed(".gemini/config/mcp_config.json", "{}\n")
        cli_settings = self.seed(".gemini/antigravity-cli/settings.json", '{"trustedWorkspaces":[]}\n')
        self.apply()
        gemini_agents = self.home / ".gemini/AGENTS.md"
        codex_agents = self.home / ".codex/AGENTS.md"
        self.assertEqual(gemini_agents.read_bytes(), codex_agents.read_bytes())
        expected_skills = sorted(
            p.name for p in (ROOT / "home/dot_agents/skills").iterdir()
            if p.is_dir() and p.name != "reverse-engineer-anything"
        ) + ["gh-stack"]
        for skill in expected_skills:
            link = self.home / ".gemini/config/skills" / skill
            self.assertTrue(link.is_symlink(), f"missing symlink for {skill}")
            self.assertEqual(link.resolve(), (self.home / ".agents/skills" / skill).resolve())
        self.assertFalse((self.home / ".gemini/config/skills/reverse-engineer-anything").exists())
        self.assertEqual(config_json.read_text(), '{"plugins":{"swarm":{"enabled":true}}}\n')
        self.assertEqual(mcp_config.read_text(), "{}\n")
        self.assertEqual(cli_settings.read_text(), '{"trustedWorkspaces":[]}\n')
        self.apply()
        self.chezmoi("verify", "--exclude", "scripts")

    def test_mbx_and_hidden_display_scoping(self):
        pin = tomllib.loads((ROOT / "home/.chezmoidata.toml").read_text())["dotfiles"]["pins"]["mrBoxington"]
        build_script = ROOT / "home/.chezmoiscripts/run_onchange_after_07-install-hidden-display-darwin.sh.tmpl"
        mise_sh_script = ROOT / "home/.chezmoiscripts/run_onchange_after_02-install-mise-tools.sh.tmpl"
        mise_ps1_script = ROOT / "home/.chezmoiscripts/run_onchange_after_02-install-mise-tools.ps1.tmpl"
        targets = [
            ("darwin", "arm64"),
            ("darwin", "amd64"),
            ("linux", "amd64"),
            ("windows", "amd64"),
        ]
        for platform, arch in targets:
            for tools_enabled in [False, True]:
                with self.subTest(platform=platform, arch=arch, tools=tools_enabled):
                    self.platform = platform
                    self.arch = arch
                    self.configure(
                        "standalone",
                        bootstrap=True,
                        modules={"tools": tools_enabled, "runtimes": False, "tools-re": False},
                    )
                    managed = self.chezmoi("managed").stdout.splitlines()
                    expect_darwin = platform == "darwin" and tools_enabled
                    expect_mbx = tools_enabled and not (platform == "darwin" and arch != "arm64")
                    expect_mbx_darwin = expect_darwin and arch == "arm64"
                    self.assertEqual(".config/mise/conf.d/mbx.toml" in managed, expect_mbx)
                    self.assertEqual(".local/share/hidden-display/hidden-display.m" in managed, expect_darwin)
                    self.assertEqual(".local/bin/mbx-build-volume" in managed, expect_mbx_darwin)
                    self.assertEqual(".local/bin" in managed, expect_mbx_darwin)
                    self.assertNotIn(".local/bin/python3.cmd", managed)
                    self.assertNotIn("Library", managed)
                    self.assertNotIn("Library/Application Support/mbx/config.toml", managed)
                    self.assertNotIn(".config/mbx/config.toml", managed)
                    self.assertNotIn("AppData/Roaming/mbx/config.toml", managed)
                    self.assertNotIn(".local/share/mbx/cargo-guard", managed)
                    if not expect_darwin:
                        self.assertNotIn(".local", managed)
                        self.assertNotIn(".local/share", managed)
                    rendered_build = self.chezmoi("execute-template", "-f", str(build_script)).stdout
                    self.assertEqual(bool(rendered_build.strip()), expect_darwin)
                    if expect_mbx:
                        mbx_body = self.chezmoi("cat", str(self.home / ".config/mise/conf.d/mbx.toml")).stdout
                        mbx_cfg = tomllib.loads(mbx_body)
                        self.assertEqual(mbx_cfg["tools"]["mr-boxington"], pin)
                        self.assertNotIn("env", mbx_cfg)
                        self.assertEqual(
                            mbx_cfg["wrappers"]["cargo"],
                            {"command": "mbx", "env": {"MBX_CARGO_SHIM_MODE": "1"}},
                        )
                    if platform != "windows" and tools_enabled:
                        rendered_mise = self.chezmoi("execute-template", "-f", str(mise_sh_script)).stdout
                        self.assertIn("mise install", rendered_mise)
                        self.assertIn("mise reshim", rendered_mise)
                        self.assertEqual("# mbx:" in rendered_mise, expect_mbx)
                    if platform == "windows" and tools_enabled:
                        rendered_ps1 = self.chezmoi("execute-template", "-f", str(mise_ps1_script)).stdout
                        self.assertIn("# mbx:", rendered_ps1)
                        self.assertIn("mise reshim", rendered_ps1)
                        self.assertIn(r"mise\command-wrappers\bin", rendered_ps1)
        # Windows with runtimes and tools keeps .local/bin/python3.cmd and mbx.toml without .local/share.
        self.platform = "windows"
        self.arch = "amd64"
        self.configure("standalone", bootstrap=False, modules={"tools": True, "runtimes": True})
        win_managed = self.chezmoi("managed").stdout.splitlines()
        self.assertIn(".local/bin/python3.cmd", win_managed)
        self.assertIn(".config/mise/conf.d/mbx.toml", win_managed)
        self.assertNotIn(".local/share", win_managed)
        self.assertNotIn(".local/share/hidden-display/hidden-display.m", win_managed)

    def test_hidden_display_build_script_installs_into_local_bin(self):
        self.platform = "darwin"
        self.configure("standalone", bootstrap=True, modules={"runtimes": False})
        self.apply()
        script = ROOT / "home/.chezmoiscripts/run_onchange_after_07-install-hidden-display-darwin.sh.tmpl"
        rendered = self.chezmoi("execute-template", "-f", str(script)).stdout
        bins = self.base / "bin"
        bins.mkdir()
        calls = self.base / "clang-calls.json"
        (bins / "xcode-select").write_text("#!/bin/sh\necho /Library/Developer/CommandLineTools\n")
        (bins / "xcode-select").chmod(0o755)
        (bins / "clang").write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "with open(os.environ['CLANG_CALLS'], 'w') as f:\n"
            "    json.dump(args, f)\n"
            "out = pathlib.Path(args[args.index('-o') + 1])\n"
            "out.write_text('#!/bin/sh\\necho stub\\n')\n"
        )
        (bins / "clang").chmod(0o755)
        env = dict(
            os.environ,
            HOME=str(self.home),
            CLANG_CALLS=str(calls),
            PATH=f"{bins}:/usr/bin:/bin",
        )
        result = subprocess.run(["bash"], input=rendered, text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.home / ".local/bin/hidden-display"
        self.assertTrue(dest.is_file())
        self.assertTrue(os.access(dest, os.X_OK))
        args = json.loads(calls.read_text())
        self.assertIn(str(self.home / ".local/share/hidden-display/hidden-display.m"), args)

    def test_fish_mise_activate_shadow_scoping_and_precedence(self):
        target = ".config/fish/conf.d/mise-activate.fish"
        for platform, profile, expected in [
            ("darwin", "standalone", True),
            ("linux", "standalone", True),
            ("windows", "standalone", False),
            ("linux", "omarchy", False),
        ]:
            with self.subTest(platform=platform, profile=profile):
                self.platform = platform
                self.configure(profile)
                managed = self.chezmoi("managed").stdout.splitlines()
                self.assertEqual(target in managed, expected)

        if os.name == "nt":
            return
        fish = shutil.which("fish")
        if not fish:
            return
        self.platform = "darwin"
        self.arch = "arm64"
        self.configure("standalone")
        self.apply()
        shadow = self.home / target
        self.assertTrue(shadow.is_file())

        # Seed stub cargo executables in both ~/.cargo/bin and mise's command-wrappers/bin.
        cargo_bin = self.home / ".cargo/bin/cargo"
        wrapper_bin = self.home / ".local/share/mise/command-wrappers/bin/cargo"
        for stub in (cargo_bin, wrapper_bin):
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.write_text("#!/bin/sh\nexit 0\n")
            stub.chmod(0o755)

        # Provide a fallback stub mise for hosts without mise (e.g. Linux CI); on hosts
        # with Homebrew mise, config.fish activates the real mise against self.home.
        stub_dir = self.base / "bin"
        stub_dir.mkdir(exist_ok=True)
        mise_stub = stub_dir / "mise"
        mise_stub.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = activate ] && [ \"$2\" = fish ]; then\n"
            "  printf 'if not contains -- \"$HOME/.local/share/mise/command-wrappers/bin\" $PATH\\n'\n"
            "  printf '  set -gx PATH \"$HOME/.local/share/mise/command-wrappers/bin\" $PATH\\n'\n"
            "  printf 'end\\n'\n"
            "fi\n"
        )
        mise_stub.chmod(0o755)

        # Simulate Homebrew's vendor_conf.d/mise-activate.fish activating mise before config.fish.
        vendor = self.base / "vendor-data/fish/vendor_conf.d/mise-activate.fish"
        vendor.parent.mkdir(parents=True)
        vendor.write_text(
            'if [ "$MISE_FISH_AUTO_ACTIVATE" != "0" ]\n'
            '  echo VENDOR_RAN\n'
            '  if command -q mise\n'
            '    mise activate fish | source\n'
            '  else if test -x /opt/homebrew/opt/mise/bin/mise\n'
            '    /opt/homebrew/opt/mise/bin/mise activate fish | source\n'
            '  end\n'
            'end\n'
        )
        env = {
            "HOME": str(self.home),
            "USER": os.environ.get("USER", "test"),
            "XDG_DATA_DIRS": str(self.base / "vendor-data"),
            "MISE_CEILING_PATHS": str(self.home.resolve()),
            "MISE_TRUSTED_CONFIG_PATHS": str(self.home.resolve() / ".config/mise"),
            "PATH": f"{stub_dir}:/usr/bin:/bin:/usr/sbin:/sbin",
        }
        with_shadow = subprocess.run(
            [fish, "-lc", "which -a cargo"],
            cwd=str(self.home),
            env=env,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(with_shadow.stderr, "")
        self.assertNotIn("VENDOR_RAN", with_shadow.stdout)
        resolved = with_shadow.stdout.splitlines()
        self.assertIn(str(wrapper_bin), resolved)
        self.assertIn(str(cargo_bin), resolved)
        self.assertLess(resolved.index(str(wrapper_bin)), resolved.index(str(cargo_bin)))

        # Removing the shadow reproduces the vendor_conf.d race: vendor activates mise
        # first, then config.fish moves ~/.cargo/bin ahead of command-wrappers/bin.
        shadow.unlink()
        without_shadow = subprocess.run(
            [fish, "-lc", "which -a cargo"],
            cwd=str(self.home),
            env=env,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertIn("VENDOR_RAN", without_shadow.stdout)
        unshadowed = [line for line in without_shadow.stdout.splitlines() if line != "VENDOR_RAN"]
        self.assertIn(str(wrapper_bin), unshadowed)
        self.assertIn(str(cargo_bin), unshadowed)
        self.assertLess(unshadowed.index(str(cargo_bin)), unshadowed.index(str(wrapper_bin)))

    def test_mbx_declarative_settings_opt_in_merge_and_preserve(self):
        # macOS Apple Silicon: opt-in merges declared keys, keeps unrelated mbx settings
        # and comments when compliant, preserves 0700 on Library directories, and opts out cleanly.
        self.platform = "darwin"
        self.arch = "arm64"
        lib_dir = self.home / "Library"
        app_support = lib_dir / "Application Support"
        app_support.mkdir(parents=True)
        lib_dir.chmod(0o700)
        app_support.chmod(0o700)
        cfg_path = self.seed(
            "Library/Application Support/mbx/config.toml",
            '# local mbx settings\nsummary = "short"\n\n[gc]\ninterval = "2h"\n',
        )
        self.configure(
            "standalone",
            mbx={"cacheDir": "/Volumes/TestBuildVol/mbx", "maxTotalSize": "40GiB"},
        )
        self.apply()
        self.assertEqual(lib_dir.stat().st_mode & 0o777, 0o700)
        self.assertEqual(app_support.stat().st_mode & 0o777, 0o700)
        self.assertEqual(cfg_path.stat().st_mode & 0o777, 0o600)
        cfg = tomllib.loads(cfg_path.read_text())
        self.assertEqual(cfg["cache_dir"], "/Volumes/TestBuildVol/mbx")
        self.assertEqual(cfg["gc"]["max_total_size"], "40GiB")
        self.assertEqual(cfg["summary"], "short")
        self.assertEqual(cfg["gc"]["interval"], "2h")

        # Compliant file retains exact bytes (including comments and formatting written by `mbx settings set`).
        custom_format = (
            '# kept comment\n'
            'cache_dir = "/Volumes/TestBuildVol/mbx"\n'
            'summary = "ci"\n\n'
            '[gc]\n'
            'max_total_size = "40GiB"\n'
            'interval = "4h"\n'
        )
        cfg_path.write_text(custom_format)
        self.apply()
        self.assertEqual(cfg_path.read_text(), custom_format)
        self.chezmoi("verify", "--exclude", "scripts")

        # Opting out stops managing mbx config without deleting local settings and restores direct mbx wrapper.
        self.configure("standalone")
        managed = self.chezmoi("managed").stdout.splitlines()
        self.assertNotIn("Library", managed)
        self.assertNotIn("Library/Application Support/mbx/config.toml", managed)
        self.assertNotIn(".local/share/mbx/cargo-guard", managed)
        self.apply()
        self.assertEqual(cfg_path.read_text(), custom_format)
        mbx_toml = tomllib.loads((self.home / ".config/mise/conf.d/mbx.toml").read_text())
        self.assertEqual(mbx_toml["wrappers"]["cargo"]["command"], "mbx")

        # Intel macOS ignores mbx config and helpers even when [data.mbx] is set.
        self.arch = "amd64"
        self.configure("standalone", mbx={"cacheDir": "/Volumes/TestBuildVol/mbx", "maxTotalSize": "40GiB"})
        intel_managed = self.chezmoi("managed").stdout.splitlines()
        self.assertNotIn("Library/Application Support/mbx/config.toml", intel_managed)
        self.assertNotIn(".local/bin/mbx-build-volume", intel_managed)
        self.assertNotIn(".local/share/mbx/cargo-guard", intel_managed)

        # Linux and Windows map [data.mbx] to their native config paths without deploying macOS guards.
        clean_env = {k: v for k, v in os.environ.items() if k not in ("XDG_CONFIG_HOME", "APPDATA")}
        for platform, target in [
            ("linux", ".config/mbx/config.toml"),
            ("windows", "AppData/Roaming/mbx/config.toml"),
        ]:
            with self.subTest(platform=platform):
                self.platform = platform
                self.arch = "amd64"
                self.configure("standalone", modules={"terminal": False}, mbx={"maxTotalSize": "30GiB"})
                managed = self.chezmoi("managed", env=clean_env).stdout.splitlines()
                self.assertIn(target, managed)
                self.assertNotIn(".local/share/mbx/cargo-guard", managed)
                self.assertNotIn(".local/bin/mbx-build-volume", managed)
                body = self.chezmoi("cat", str(self.home / target), env=clean_env).stdout
                self.assertEqual(tomllib.loads(body), {"gc": {"max_total_size": "30GiB"}})
                mbx_toml = tomllib.loads(self.chezmoi("cat", str(self.home / ".config/mise/conf.d/mbx.toml"), env=clean_env).stdout)
                self.assertEqual(mbx_toml["wrappers"]["cargo"]["command"], "mbx")
                # Without [data.mbx] and with terminal=False, Windows also ignores AppData.
                self.configure("standalone", modules={"terminal": False})
                off_managed = self.chezmoi("managed", env=clean_env).stdout.splitlines()
                self.assertNotIn(target, off_managed)
                if platform == "windows":
                    self.assertNotIn("AppData", off_managed)

        # On Linux and Windows, a redirected XDG_CONFIG_HOME or APPDATA fails cleanly.
        self.platform = "linux"
        self.arch = "amd64"
        self.configure("standalone", mbx={"maxTotalSize": "30GiB"})
        bad_xdg = self.chezmoi("managed", check=False, env=dict(clean_env, XDG_CONFIG_HOME="/tmp/custom-xdg"))
        self.assertNotEqual(bad_xdg.returncode, 0)
        self.assertIn("XDG_CONFIG_HOME", bad_xdg.stderr)

        self.platform = "windows"
        self.arch = "amd64"
        self.configure("standalone", mbx={"maxTotalSize": "30GiB"})
        bad_appdata = self.chezmoi("managed", check=False, env=dict(clean_env, APPDATA=r"D:\Roaming"))
        self.assertNotEqual(bad_appdata.returncode, 0)
        self.assertIn("APPDATA", bad_appdata.stderr)

    def test_mbx_settings_validation_and_init_survival(self):
        self.platform = "darwin"
        self.arch = "arm64"
        invalid_cases = [
            ({"unknownKey": "x"}, "Unknown mbx setting"),
            ({"maxTotalSize": ""}, "non-empty single-line string"),
            ({"maxTotalSize": "40gig"}, "not a valid size"),
            ({"maxTotalSize": "0.5"}, "not a valid size"),
            ({"maxTotalSize": "0.5B"}, "at least 1 byte"),
            ({"maxTotalSize": "00.5B"}, "at least 1 byte"),
            ({"maxTotalSize": "0.999999999999999999B"}, "at least 1 byte"),
            ({"maxTotalSize": "0.0001KiB"}, "at least 1 byte"),
            ({"maxTotalSize": "0.0009KiB"}, "at least 1 byte"),
            ({"maxTotalSize": "0.0000001MiB"}, "at least 1 byte"),
            ({"maxTotalSize": "0.00000095367431640624MiB"}, "at least 1 byte"),
            ({"maxTotalSize": "0.0000000001GiB"}, "at least 1 byte"),
            ({"maxTotalSize": "0.0000000000001TiB"}, "at least 1 byte"),
            ({"maxTotalSize": "0GiB"}, "at least 1 byte"),
            ({"maxTotalSize": "999999999999999999999"}, "not a valid size"),
            ({"cacheDir": "/volumes/TestBuildVol/mbx"}, "canonical '/Volumes/<Name>/...'"),
            ({"cacheDir": "//Volumes/TestBuildVol/mbx"}, "duplicate '/'"),
            ({"cacheDir": "/./Volumes/TestBuildVol/mbx"}, "'.' or '..'"),
            ({"cacheDir": "/Volumes/"}, "must include a volume name"),
            ({"cacheDir": "/Volumes"}, "canonical '/Volumes/<Name>/...'"),
            ({"cacheDir": "/Volumes/Cache/../escape"}, "'.' or '..'"),
        ]
        for bad_mbx, expected_err in invalid_cases:
            with self.subTest(mbx=bad_mbx):
                self.configure("standalone", mbx=bad_mbx)
                result = self.chezmoi("managed", check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected_err, result.stderr)

        # Non-table `mbx = false` must fail validation rather than silently defaulting to empty.
        self.configure("standalone")
        self.config.write_text(self.config.read_text().replace("[data.modules]", "mbx = false\n[data.modules]"))
        non_table = self.chezmoi("managed", check=False)
        self.assertNotEqual(non_table.returncode, 0)
        self.assertIn("[data.mbx] must be a TOML table", non_table.stderr)

        # Valid >= 1 byte fractional sizes across units pass validation.
        for valid_size in ("0.001KiB", "0.00000095367431640625MiB", "0.000001MiB"):
            with self.subTest(valid_maxTotalSize=valid_size):
                self.configure("standalone", mbx={"maxTotalSize": valid_size})
                ok = self.chezmoi("managed", check=False)
                self.assertEqual(ok.returncode, 0, ok.stderr)

        # Valid [data.mbx] (including minFreeSize = "none") survives chezmoi init cleanly without prompting.
        self.configure(
            "standalone",
            mbx={"cacheDir": "/Volumes/TestBuildVol/mbx", "maxTotalSize": "40GiB", "minFreeSize": "none"},
        )
        self.chezmoi("init")
        data = tomllib.loads(self.config.read_text())["data"]
        self.assertEqual(
            data["mbx"],
            {"cacheDir": "/Volumes/TestBuildVol/mbx", "maxTotalSize": "40GiB", "minFreeSize": "none"},
        )

    def test_mbx_cargo_guard_missing_volume_and_passthrough(self):
        self.platform = "darwin"
        self.arch = "arm64"
        mise_script = ROOT / "home/.chezmoiscripts/run_onchange_after_02-install-mise-tools.sh.tmpl"

        # Capture mise bootstrap hash without [data.mbx].
        self.configure("standalone", bootstrap=True)
        mise_without = self.chezmoi("execute-template", "-f", str(mise_script)).stdout

        # Opt into a /Volumes/... build cache.
        self.configure(
            "standalone",
            bootstrap=True,
            mbx={"cacheDir": "/Volumes/TestBuildVol/mbx", "maxTotalSize": "40GiB"},
        )
        mise_with = self.chezmoi("execute-template", "-f", str(mise_script)).stdout
        self.assertNotEqual(mise_without, mise_with)

        self.apply()
        guard = self.home / ".local/share/mbx/cargo-guard"
        self.assertTrue(guard.is_file())
        self.assertTrue(os.access(guard, os.X_OK))
        syntax = subprocess.run(["sh", "-n", str(guard)], text=True, capture_output=True)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        mbx_toml = tomllib.loads((self.home / ".config/mise/conf.d/mbx.toml").read_text())
        self.assertEqual(mbx_toml["wrappers"]["cargo"]["command"], str(guard))

        # Test every branch of cargo-guard using a fake volumes root and recording stubs.
        bins = self.base / "guard-bins"
        bins.mkdir()
        trace = self.base / "mbx-calls.log"
        mbx_stub = bins / "mbx"
        mbx_stub.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = "settings" ] && [ "$2" = "get" ]; then\n'
            '  if [ "${FAKE_SETTINGS_FAIL:-0}" = "1" ]; then\n'
            '    echo "parse error" >&2\n'
            '    exit 1\n'
            '  fi\n'
            '  case "$3" in\n'
            '    cache_dir) printf "%s\\n" "${FAKE_MBX_CACHE_DIR:-}" ;;\n'
            '    target.root) printf "%s\\n" "${FAKE_MBX_TARGET_ROOT:-}" ;;\n'
            '  esac\n'
            '  exit 0\n'
            'fi\n'
            'printf "%s\\n" "$*" >> "$TRACE"\n'
        )
        mbx_stub.chmod(0o755)
        fake_volumes = self.base / "fake-volumes"
        fake_volumes.mkdir()
        # Stub BSD stat supporting both `stat -f '%d' -- a b` and `stat -L -f '%d' -- p`.
        stat_stub = bins / "stat"
        stat_stub.write_text(
            '#!/bin/sh\n'
            'follow=0\n'
            'while [ "$#" -gt 0 ]; do\n'
            '  case "$1" in\n'
            '    -L) follow=1; shift ;;\n'
            '    -f) shift 2 ;;\n'
            '    --) shift; break ;;\n'
            '    *) break ;;\n'
            '  esac\n'
            'done\n'
            'if [ "$follow" -eq 1 ]; then\n'
            '  if [ -n "${FAKE_PROBE_DEV:-}" ]; then\n'
            '    printf "%s\\n" "$FAKE_PROBE_DEV"\n'
            '  else\n'
            '    case "$1" in\n'
            f'      "{fake_volumes}/TestBuildVol"*) printf "%s\\n" "$FAKE_VOL_DEV" ;;\n'
            '      *) printf "%s\\n" "$FAKE_PARENT_DEV" ;;\n'
            '    esac\n'
            '  fi\n'
            'else\n'
            '  printf "%s\\n%s\\n" "$FAKE_PARENT_DEV" "$FAKE_VOL_DEV"\n'
            'fi\n'
        )
        stat_stub.chmod(0o755)

        base_env = {
            "HOME": str(self.home),
            "PATH": f"{bins}:/usr/bin:/bin",
            "TRACE": str(trace),
            "MBX_VOLUMES_ROOT": str(fake_volumes),
            "MBX_CACHE_DIR": str(fake_volumes / "TestBuildVol/mbx"),
            "FAKE_MBX_CACHE_DIR": str(fake_volumes / "TestBuildVol/mbx"),
            "FAKE_PARENT_DEV": "100",
            "FAKE_VOL_DEV": "200",
        }

        # 1. Unmounted volume -> fails fast with actionable mount error, never invokes mbx.
        r = subprocess.run([str(guard), "check"], env=base_env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("is not mounted", r.stderr)
        self.assertIn('diskutil mount "TestBuildVol"', r.stderr)
        self.assertFalse(trace.exists())

        # 2. Non-building queries, global flags, subcommand --help, install --list, clean/fmt/tree/report, and MBX_DISABLE bypass guard.
        for args, extra_env in [
            (["--version"], {}),
            (["--color", "never", "metadata", "--no-deps"], {}),
            (["--directory", "/tmp", "clean"], {}),
            (["fmt", "--check"], {}),
            (["tree"], {}),
            (["report", "sessions"], {}),
            (["+nightly", "metadata", "--no-deps"], {}),
            (["build", "--help"], {}),
            (["install", "--list"], {}),
            (["locate-project"], {}),
            (["check"], {"MBX_DISABLE": "1"}),
            (["check"], {"MBX_DISABLE": "true"}),
            (["check"], {"MBX_DISABLE": ""}),
            (["check"], {"MBX_CACHE_DIR": str(self.base / "local-cache")}),
        ]:
            res = subprocess.run([str(guard), *args], env=dict(base_env, **extra_env), text=True, capture_output=True)
            self.assertEqual(res.returncode, 0, f"args={args} err={res.stderr}")
        self.assertEqual(len(trace.read_text().splitlines()), 14)
        trace.unlink()

        # Empty MBX_CACHE_DIR="" must be refused (pinned mbx resolves it relative to cwd).
        empty_env_res = subprocess.run(
            [str(guard), "check"],
            env=dict(base_env, MBX_CACHE_DIR=""),
            text=True,
            capture_output=True,
        )
        self.assertEqual(empty_env_res.returncode, 1)
        self.assertIn("empty string", empty_env_res.stderr)

        # 3. `cargo install --version <ver> <crate>` is NOT a version query and MUST remain guarded.
        inst = subprocess.run(
            [str(guard), "install", "--version", "1.0.0", "demo"],
            env=base_env,
            text=True,
            capture_output=True,
        )
        self.assertEqual(inst.returncode, 1)
        self.assertIn("is not mounted", inst.stderr)

        # 4. MBX_DISABLE=0 and MBX_DISABLE=false keep guard active.
        for val in ("0", "false", "FALSE"):
            res = subprocess.run([str(guard), "check"], env=dict(base_env, MBX_DISABLE=val), text=True, capture_output=True)
            self.assertEqual(res.returncode, 1)
            self.assertIn("is not mounted", res.stderr)

        # 5. Shadow directory on parent filesystem (same st_dev) -> refuses to write to Data volume.
        vol_dir = fake_volumes / "TestBuildVol"
        vol_dir.mkdir()
        shadow_res = subprocess.run(
            [str(guard), "build", "--release"],
            env=dict(base_env, FAKE_PARENT_DEV="100", FAKE_VOL_DEV="100"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(shadow_res.returncode, 1)
        self.assertIn("not a mounted volume", shadow_res.stderr)
        self.assertIn("snapshotted Data volume", shadow_res.stderr)
        self.assertFalse(trace.exists())

        # 6. Symlink below a mounted volume pointing back onto parent filesystem -> refused!
        symlink_res = subprocess.run(
            [str(guard), "build"],
            env=dict(base_env, FAKE_PARENT_DEV="100", FAKE_VOL_DEV="200", FAKE_PROBE_DEV="100"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(symlink_res.returncode, 1)
        self.assertIn("resolves outside mounted volume", symlink_res.stderr)
        self.assertFalse(trace.exists())

        # 7. Broken symlink at cache_dir -> refused!
        (vol_dir / "mbx").symlink_to(self.base / "missing-target")
        broken_res = subprocess.run([str(guard), "build"], env=base_env, text=True, capture_output=True)
        self.assertEqual(broken_res.returncode, 1)
        self.assertIn("broken symlink", broken_res.stderr)
        (vol_dir / "mbx").unlink()

        # 7b. Broken symlink at default `<cache_dir>/targets` -> refused even when target.root is unset!
        (vol_dir / "mbx").mkdir()
        (vol_dir / "mbx/targets").symlink_to(self.base / "missing-targets")
        broken_tr = subprocess.run([str(guard), "build"], env=base_env, text=True, capture_output=True)
        self.assertEqual(broken_tr.returncode, 1)
        self.assertIn("default target root", broken_tr.stderr)
        (vol_dir / "mbx/targets").unlink()

        # 8. Config drift (off-volume, different /Volumes/<Other>, unset, parse error, duplicate slashes, or off-volume target.root) -> refused!
        no_env_cache = {k: v for k, v in base_env.items() if k != "MBX_CACHE_DIR"}

        drift_res = subprocess.run(
            [str(guard), "build"],
            env=dict(no_env_cache, FAKE_MBX_CACHE_DIR="/Users/example/Library/Caches/mbx"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(drift_res.returncode, 1)
        self.assertIn("drifted off the declared build volume", drift_res.stderr)

        other_vol_res = subprocess.run(
            [str(guard), "build"],
            env=dict(no_env_cache, FAKE_MBX_CACHE_DIR=f"{fake_volumes}/OtherVol/mbx"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(other_vol_res.returncode, 1)
        self.assertIn("drifted off the declared build volume", other_vol_res.stderr)

        unset_res = subprocess.run(
            [str(guard), "build"],
            env=dict(no_env_cache, FAKE_MBX_CACHE_DIR=""),
            text=True,
            capture_output=True,
        )
        self.assertEqual(unset_res.returncode, 1)
        self.assertIn("has no cache_dir", unset_res.stderr)

        parse_err_res = subprocess.run(
            [str(guard), "build"],
            env=dict(no_env_cache, FAKE_SETTINGS_FAIL="1"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(parse_err_res.returncode, 1)
        self.assertIn("failed to read cache_dir", parse_err_res.stderr)

        dup_slash_res = subprocess.run(
            [str(guard), "build"],
            env=dict(no_env_cache, FAKE_MBX_CACHE_DIR=f"{fake_volumes}/TestBuildVol//mbx"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(dup_slash_res.returncode, 1)
        self.assertIn("non-canonical cache_dir", dup_slash_res.stderr)

        off_tr_res = subprocess.run(
            [str(guard), "build"],
            env=dict(no_env_cache, FAKE_MBX_TARGET_ROOT="/tmp/off-volume-targets"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(off_tr_res.returncode, 1)
        self.assertIn("target.root", off_tr_res.stderr)
        self.assertIn("resolves outside mounted volume", off_tr_res.stderr)
        self.assertFalse(trace.exists())

        # 9. Properly mounted volume (distinct st_dev) -> passes through to mbx with exact args.
        ok_res = subprocess.run([str(guard), "build", "--release"], env=base_env, text=True, capture_output=True)
        self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
        self.assertEqual(trace.read_text().splitlines(), ["build --release"])

    def test_mbx_build_volume_bootstrap_check_is_non_blocking_and_no_sudo(self):
        script = ROOT / "home/.chezmoiscripts/run_onchange_after_08-check-mbx-build-volume-darwin.sh.tmpl"

        # Disabled when [data.mbx] is unset or non-Volumes or non-darwin/arm64.
        for platform, arch, mbx, expect_rendered in [
            ("darwin", "arm64", None, False),
            ("darwin", "arm64", {"maxTotalSize": "40GiB"}, False),
            ("darwin", "amd64", {"cacheDir": "/Volumes/TestBuildVol/mbx"}, False),
            ("linux", "amd64", {"cacheDir": "/Volumes/TestBuildVol/mbx"}, False),
            ("darwin", "arm64", {"cacheDir": "/Volumes/TestBuildVol/mbx", "maxTotalSize": "40GiB"}, True),
        ]:
            with self.subTest(platform=platform, arch=arch, mbx=mbx):
                self.platform = platform
                self.arch = arch
                self.configure("standalone", bootstrap=True, mbx=mbx)
                rendered = self.chezmoi("execute-template", "-f", str(script)).stdout
                self.assertEqual(bool(rendered.strip()), expect_rendered)
                if expect_rendered:
                    code_lines = [
                        line for line in rendered.splitlines()
                        if line.strip() and not line.strip().startswith("#") and not line.strip().startswith("echo ")
                    ]
                    self.assertNotIn("sudo", "\n".join(code_lines))
                    syntax = subprocess.run(["bash", "-n"], input=rendered, text=True, capture_output=True)
                    self.assertEqual(syntax.returncode, 0, syntax.stderr)

        # Execute rendered script with passing and failing stub checkers.
        self.platform = "darwin"
        self.arch = "arm64"
        self.configure(
            "standalone",
            bootstrap=True,
            mbx={"cacheDir": "/Volumes/TestBuildVol/mbx", "maxTotalSize": "40GiB"},
        )
        rendered = self.chezmoi("execute-template", "-f", str(script)).stdout
        checker = self.home / ".local/bin/mbx-build-volume"
        checker.parent.mkdir(parents=True, exist_ok=True)
        checker.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$ARGS_LOG"\nexit "$STUB_RC"\n')
        checker.chmod(0o755)
        args_log = self.base / "checker-args.log"

        ok = subprocess.run(
            ["bash"],
            input=rendered,
            env=dict(os.environ, HOME=str(self.home), ARGS_LOG=str(args_log), STUB_RC="0"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertEqual(ok.stderr, "")
        self.assertIn("--quiet-ok", args_log.read_text())
        self.assertIn(f"--chezmoi-config {self.config}", args_log.read_text())
        self.assertIn("/Volumes/TestBuildVol/mbx", args_log.read_text())

        drifted = subprocess.run(
            ["bash"],
            input=rendered,
            env=dict(os.environ, HOME=str(self.home), ARGS_LOG=str(args_log), STUB_RC="1"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(drifted.returncode, 0)
        self.assertIn("incomplete or has drifted", drifted.stderr)


if __name__ == "__main__":
    unittest.main()
