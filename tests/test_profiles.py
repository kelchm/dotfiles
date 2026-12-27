"""Exercise real chezmoi renders/applies without touching the user's home."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHEZMOI = os.environ.get("CHEZMOI") or shutil.which("chezmoi")
DEFAULTS = tomllib.loads((ROOT / "home/.chezmoidata.toml").read_text())["dotfiles"]["profiles"]
MODULES = tuple(DEFAULTS["standalone"])
COLIMA = "[data.colima]\ncpu = 4\nmemory = 8\n"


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

    def configure(self, profile="omarchy", *, bootstrap=False, extra="", **overrides):
        data = dict(profile=profile, name="Test User", email="test@example.com",
                    signingMethod="none", signingKey="", sshAgent="system",
                    bootstrap=bootstrap)
        modules = dict(DEFAULTS[profile])
        modules.update(overrides.pop("modules", {}))
        data.update(overrides)
        text = "[data]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in data.items())
        text += "[data.modules]\n" + "".join(f"{k} = {str(v).lower()}\n" for k, v in modules.items())
        if extra:
            text += "\n" + extra.lstrip("\n")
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
        for harness in [".agents/skills", ".claude/skills", ".codex/skills", ".gemini/config/skills", ".pi/agent/skills"]:
            self.assertTrue((self.home / harness / "omarchy").is_symlink())
        for harness in [".claude/skills", ".codex/skills", ".pi/agent/skills"]:
            for skill in ["pr-monitor", "gh-stack"]:
                self.assertEqual((self.home / harness / skill).resolve(),
                                 self.home / ".agents/skills" / skill)
        self.assertEqual(
            json.loads((self.home / ".gemini/config/skills.json").read_text()),
            {"entries": [{"path": "~/.agents/skills"}]},
        )
        self.assertFalse((self.home / ".gemini/config/skills/pr-monitor").exists())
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

    def assert_mise_reapply_is_stable(self, p):
        first = p.read_bytes()
        self.apply()
        self.assertEqual(p.read_bytes(), first)

    def test_omarchy_opencode_drops_npm_allow_builds(self):
        # mise's github backend for opencode rejects npm's allow_builds option.
        self.configure()
        cases = [
            ("table", '[tools.opencode]\nversion = "latest"\nallow_builds = ["@opencode/cli"]\n',
             "latest"),
            ("inline", 'tools.opencode = { version = "latest", allow_builds = ["@opencode/cli"] }\n',
             "latest"),
            ("old version", '[tools.opencode]\nversion = "1.0.0"\nallow_builds = ["@opencode/cli"]\n',
             "latest"),
            ("only allow_builds", '[tools.opencode]\nallow_builds = ["@opencode/cli"]\n', "latest"),
            ("with os", '[tools.opencode]\nversion = "latest"\nallow_builds = ["@opencode/cli"]\nos = ["linux"]\n',
             {"version": "latest", "os": ["linux"]}),
            ("with install_env", '[tools.opencode]\nversion = "latest"\nallow_builds = ["@opencode/cli"]\n'
             'install_env = { CUSTOM = "keep" }\n',
             {"version": "latest", "install_env": {"CUSTOM": "keep"}}),
            ("npm alias", '[tools."npm:@opencode/cli"]\nversion = "latest"\nallow_builds = ["@opencode/cli"]\n',
             "latest"),
            ("npm alias with install_env", '[tools."npm:@opencode/cli"]\nversion = "latest"\n'
             'allow_builds = ["@opencode/cli"]\ninstall_env = { CUSTOM = "keep" }\n',
             {"version": "latest", "install_env": {"CUSTOM": "keep"}}),
            ("npm alias with local opencode", '[tools.opencode]\nversion = "latest"\nos = ["linux"]\n'
             '[tools."npm:@opencode/cli"]\nversion = "latest"\nallow_builds = ["@opencode/cli"]\n',
             {"version": "latest", "os": ["linux"]}),
        ]
        for name, text, expected in cases:
            with self.subTest(name):
                p = self.seed(".config/mise/config.toml", text)
                self.apply()
                rendered = p.read_text()
                self.assertNotIn("allow_builds", rendered)
                tools = tomllib.loads(rendered)["tools"]
                self.assertEqual(tools["opencode"], expected)
                self.assertNotIn("npm:@opencode/cli", tools)
                self.assert_mise_reapply_is_stable(p)

    def test_omarchy_compliant_opencode_table_is_not_rewritten(self):
        self.configure()
        self.apply()
        p = self.home / ".config/mise/config.toml"
        text = p.read_text().replace('opencode = "latest"\n', "")
        self.assertNotIn("opencode =", text)
        p.write_text("# personal comment\n" + text + '\n[tools.opencode]\nversion = "latest"\n')
        original = p.read_bytes()
        self.apply()
        self.assertEqual(p.read_bytes(), original)

    def test_standalone_keeps_npm_opencode_allow_builds(self):
        self.configure("standalone")
        expected = {"version": "latest", "allow_builds": ["@opencode/cli"]}
        cases = [
            ("fresh", None),
            ("existing", '[tools."npm:@opencode/cli"]\nversion = "1.0.0"\nallow_builds = ["@opencode/cli"]\n'),
            ("opencode alias", '[tools.opencode]\nversion = "latest"\nallow_builds = ["@opencode/cli"]\n'),
        ]
        for name, text in cases:
            with self.subTest(name):
                p = self.home / ".config/mise/config.toml"
                if text is None:
                    p.unlink(missing_ok=True)
                else:
                    self.seed(".config/mise/config.toml", text)
                self.apply()
                tools = tomllib.loads(p.read_text())["tools"]
                self.assertEqual(tools["npm:@opencode/cli"], expected)
                self.assertNotIn("opencode", tools)
                self.assert_mise_reapply_is_stable(p)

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
        local = self.seed(
            ".codex/config.toml",
            'model_context_window = 872000\n'
            '[mcp_servers.local]\ncommand = "local-server"\n\n'
            '[apps.connector_76869538009648d5b282a4bb21c3d157]\nenabled = false\n',
        )
        original = local.read_bytes()
        stale_gemini_link = self.home / ".gemini/config/skills/reverse-engineer-anything"
        stale_gemini_link.parent.mkdir(parents=True, exist_ok=True)
        stale_gemini_link.symlink_to("../../../.agents/skills/reverse-engineer-anything")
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
        for harness in [".claude/skills", ".codex/skills", ".pi/agent/skills"]:
            self.assertEqual((self.home / harness / skill.name).resolve(), skill.resolve())
        self.assertFalse(stale_gemini_link.exists() or stale_gemini_link.is_symlink())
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
        pins = tomllib.loads((ROOT / "home/.chezmoidata.toml").read_text())["dotfiles"]["pins"]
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
                self.assertIn(".gemini/config/skills.json", managed)
                self.assertNotIn(".gemini/config/skills/pr-monitor", managed)
                self.assertNotIn(".gemini/config/skills/reverse-engineer-anything", managed)
                self.assertIn(".pi/agent/extensions/spark.ts", managed)
                self.assertIn(".pi/agent/extensions/talaria.ts", managed)
                self.assertFalse(any("/tests/" in target for target in managed))
                self.assertFalse(any("build-onedark-theme" in target for target in managed))
                self.assertEqual(".bashrc" in managed, platform != "windows")
                self.assertEqual(".config/iterm2/com.googlecode.iterm2.plist" in managed, platform == "darwin")
                self.assertEqual("Documents/PowerShell/profile.ps1" in managed, platform == "windows")
                body = self.chezmoi("cat", str(mise)).stdout
                config = tomllib.loads(body)
                self.assertEqual(config["tools"]["node"], "lts")
                self.assertEqual(config["tools"]["python"], "3.12")
                self.assertEqual(config["tools"]["aqua:cli/cli"], pins["gh"])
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

    @unittest.skipIf(os.name == "nt", "uses POSIX stubs")
    def test_gh_stack_follows_its_pin(self):
        pin = tomllib.loads((ROOT / "home/.chezmoidata.toml").read_text())["dotfiles"]["pins"]["ghStack"]
        data = self.home / "data/gh"
        current, previous = data / "extensions/gh-stack", data / "gh-stack.previous"
        stub = self.seed("bin/gh", """#!/bin/sh
dir="$XDG_DATA_HOME/gh/extensions/gh-stack"
case "$1 $2" in
  "extension list")
    printf 'gh local\\t\\t\\ngh other\\towner/gh-other\\tv1.0.0\\n'
    [ ! -s "$dir/version" ] || printf 'gh stack\\tgithub/gh-stack\\t%s\\n' "$(cat "$dir/version")" ;;
  "extension install")
    echo "$*" >> "$HOME/installs"
    mkdir "$dir" || exit 1
    [ -z "$FAIL" ] || exit 1
    echo "$5" > "$dir/version" ;;
  *) exit 1 ;;
esac
""")
        stub.chmod(0o755)
        # name, installed ("" is unrecognized), leftover copy, install fails, locked folder, expected version, installs
        cases = [
            ("missing", None, None, False, None, pin, 1),
            ("missing with leftovers", None, "v0.0.1", False, None, pin, 1),
            ("current", pin, None, False, None, pin, 0),
            ("current with leftovers", pin, "v0.0.1", False, None, pin, 0),
            ("current with stuck leftovers", pin, "v0.0.1", False, previous, pin, 0),
            ("older", "v0.0.1", None, False, None, pin, 1),
            ("newer", "v99.0.0", None, False, None, pin, 1),
            ("install fails", "v0.0.1", None, True, None, "v0.0.1", 1),
            ("install fails with leftovers", "v0.0.2", "v0.0.1", True, None, "v0.0.2", 1),
            ("leftovers are not restored", None, "v0.0.1", True, None, None, 1),
            ("unrecognized copy is kept", "", "v0.0.1", True, None, "", 1),
            ("cannot move", "v0.0.1", None, False, current.parent, "v0.0.1", 0),
            ("cannot clear leftovers", "v0.0.2", "v0.0.1", False, previous, "v0.0.2", 0),
        ]
        shells = [("darwin", "sh", ["/bin/bash"])]
        if shutil.which("pwsh"):
            shells.append(("windows", "ps1", [shutil.which("pwsh"), "-NoProfile", "-File"]))
        for platform, extension, command in shells:
            self.platform = platform
            self.configure("standalone", bootstrap=True)
            template = ROOT / f"home/.chezmoiscripts/run_onchange_after_06-install-gh-extensions.{extension}.tmpl"
            script = self.seed(f"script.{extension}", self.chezmoi("execute-template", "-f", str(template)).stdout)
            # The PowerShell script joins PATH with semicolons, so keep the stub away from both ends.
            path = f"/nonexistent:{self.home / 'bin'}:/usr/bin:/bin:/nonexistent"
            env = dict(os.environ, HOME=str(self.home), LOCALAPPDATA=str(self.home), XDG_DATA_HOME=str(self.home / "data"),
                       MISE_DATA_DIR=str(self.home / "mise"), PATH=path)
            for name, installed, aside, fail, locked, expected, installs in cases:
                with self.subTest(shell=extension, case=name):
                    shutil.rmtree(data, ignore_errors=True)
                    current.parent.mkdir(parents=True)
                    for folder, version in ((current, installed), (previous, aside)):
                        if version is not None:
                            folder.mkdir()
                            (folder / "version").write_text(version)
                    self.seed("installs", "")
                    if locked:
                        locked.chmod(0o555)
                    try:
                        result = subprocess.run([*command, str(script)], env=dict(env, FAIL="1" if fail else ""),
                                                text=True, capture_output=True)
                    finally:
                        stuck = previous.exists()
                        if locked:
                            locked.chmod(0o755)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    version = current / "version"
                    self.assertEqual(version.read_text().strip() if version.exists() else None, expected, result.stderr)
                    # Leftovers outlast a run only when they are stuck or nothing was installed.
                    self.assertEqual(stuck, locked == previous or (fail and not installed and aside is not None))
                    calls = (self.home / "installs").read_text().splitlines()
                    self.assertEqual(calls, [f"extension install github/gh-stack --pin {pin}"] * installs)

    def test_builder_bootstrap(self):
        self.platform = "darwin"
        self.configure("standalone", bootstrap=True, extra=COLIMA)
        script = ROOT / "home/.chezmoiscripts/run_onchange_after_11-configure-builders.sh.tmpl"
        bins = self.home / "bin"
        for cmd in ("colima", "launchctl", "docker"):
            stub = self.seed("bin/" + cmd, """#!/bin/bash
echo "${0##*/} $*" >> "$HOME/calls"
case "$*" in
  "print "*/io.kelch.colima|"buildx inspect spark") test -e "$HOME/exists" ;;
esac
""")
            stub.chmod(0o755)
        (bins / "id").symlink_to(shutil.which("id"))
        env = dict(os.environ, HOME=str(self.home), PATH=str(bins))

        def run():
            body = self.chezmoi("execute-template", "-f", str(script), env=env).stdout
            calls = self.home / "calls"
            calls.write_text("")
            subprocess.run(["/bin/bash", "-c", body], env=env, check=True)
            return calls.read_text()

        calls = run()
        self.assertIn("launchctl bootstrap gui/", calls)
        self.assertNotIn("docker", calls)
        self.seed("Development/Personal/home-lab/kubeconfig", "")
        self.assertIn("docker buildx create --name spark --driver remote kube-pod://spark-builder-0?namespace=build&container=buildkit", run())
        self.seed("exists", "")
        self.assertNotRegex(run(), "bootstrap|create")
        (bins / "docker").unlink()
        self.assertNotIn("docker", run())
        # An installed Colima alone never starts a VM.
        (self.home / "exists").unlink()
        self.assertIn("bootstrap", run())
        self.configure("standalone", bootstrap=True)
        self.assertEqual(run(), "")

    def test_colima_is_opt_in_per_mac(self):
        plist = "Library/LaunchAgents/io.kelch.colima.plist"
        template = ".colima/_templates/default.yaml"
        self.seed("Development/Personal/home-lab/kubeconfig", "")
        for platform in ("darwin", "linux", "windows"):
            for extra in ("", COLIMA):
                with self.subTest(platform=platform, declared=bool(extra)):
                    self.platform = platform
                    self.configure("standalone", extra=extra)
                    expected = platform == "darwin" and bool(extra)
                    managed = self.chezmoi("managed").stdout.splitlines()
                    self.assertEqual(plist in managed, expected)
                    self.assertEqual(template in managed, expected)
                    agents = self.chezmoi("cat", str(self.home / ".codex/AGENTS.md")).stdout
                    self.assertEqual("shared Colima" in agents, expected)
                    self.assertEqual("--builder spark" in agents, expected or platform != "darwin")
                    self.assertIn("Kill by PID", agents)

        self.platform = "darwin"
        self.configure("standalone", extra=COLIMA)
        self.chezmoi("init")
        self.assertEqual(tomllib.loads(self.config.read_text())["data"]["colima"], {"cpu": 4, "memory": 8})
        config = self.chezmoi("cat", str(self.home / template)).stdout.splitlines()
        for line in ("cpu: 4", "memory: 8", "disk: 60", "runtime: docker", "mounts: []"):
            self.assertIn(line, config)

        # Init also keeps it beside [data.mbx], and re-init changes nothing.
        self.configure("standalone", extra=COLIMA + '[data.mbx]\n"gc.max_size" = "15GiB"\n')
        self.chezmoi("init")
        first = self.config.read_text()
        self.assertEqual(tomllib.loads(first)["data"]["colima"], {"cpu": 4, "memory": 8})
        self.assertEqual(tomllib.loads(first)["data"]["mbx"], {"gc.max_size": "15GiB"})
        self.chezmoi("init")
        self.assertEqual(self.config.read_text(), first)

        # Without the tools module there is no managed VM to describe.
        self.configure("standalone", extra=COLIMA, modules={"tools": False, "runtimes": False, "tools-re": False})
        self.assertNotIn(plist, self.chezmoi("managed").stdout)
        agents = self.chezmoi("cat", str(self.home / ".codex/AGENTS.md")).stdout
        self.assertNotIn("shared Colima", agents)
        self.assertNotIn("--builder spark", agents)

        # Missing or invalid sizes fail before anything is applied.
        for sizes in ("cpu = 4", "cpu = -1\nmemory = 8", "cpu = 4\nmemory = false", 'cpu = 4\nmemory = "8\\ndisk: 1"'):
            with self.subTest(sizes=sizes):
                self.configure("standalone", extra=f"[data.colima]\n{sizes}\n")
                result = self.chezmoi("managed", check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("memory", result.stderr)

    def test_spark_requires_local_kubeconfig(self):
        self.platform = "darwin"
        self.configure("standalone", sshAgent="1password", bootstrap=True, extra=COLIMA)
        original = "ServerAliveInterval 30\nHost *\n    User local\n"
        config = self.seed(".ssh/config", original)
        self.apply()
        without = config.read_text()
        self.assertNotIn("spark-nix", without)
        kube = self.seed("Development/Personal/home-lab/kubeconfig", "")
        self.apply()
        text = config.read_text()
        self.assertTrue(text.startswith("ServerAliveInterval 30\n# BEGIN dotfiles: spark-nix"))
        self.assertLess(text.index("Host spark-nix"), text.index("Host *"))
        self.assertIn("kubectl -n build exec -i spark-builder-0 -c nix", text)
        self.assertIn("--builder spark", (self.home / ".codex/AGENTS.md").read_text())
        self.apply()
        self.assertEqual(config.read_text(), text)
        kube.unlink()
        self.apply()
        self.assertEqual(config.read_text(), without)
        self.assertNotIn("--builder spark", (self.home / ".codex/AGENTS.md").read_text())

        # The SSH host needs only the kubeconfig, not Colima.
        self.seed("Development/Personal/home-lab/kubeconfig", "")
        self.configure("standalone", sshAgent="1password", bootstrap=True)
        self.apply()
        self.assertEqual(config.read_text(), text)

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

    def test_global_gitignore_adds_local_mise_files_and_keeps_machine_lines(self):
        self.configure()
        self.apply()
        p = self.home / ".config/git/ignore"
        self.assertEqual(p.read_text(), "mise.local.*\nmise.*.local.*\n")

        p.write_text("**/.claude/settings.local.json\nmise.local.*")
        self.apply()
        self.assertEqual(p.read_text(), "**/.claude/settings.local.json\nmise.local.*\nmise.*.local.*\n")
        self.apply()
        self.assertEqual(p.read_text().count("mise.local.*"), 1)

        repo = self.base / "repo"
        subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
        env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"))
        for name, ignored in [("mise.local.toml", True), ("mise.local.lock", True), ("mise.dev.local.toml", True),
                              ("mise.toml", False), ("mise.lock", False)]:
            with self.subTest(name=name):
                result = subprocess.run(["git", "-C", str(repo), "check-ignore", name], env=env, capture_output=True)
                self.assertEqual(result.returncode == 0, ignored)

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
        for harness in [".claude/skills", ".codex/skills", ".pi/agent/skills"]:
            self.assertEqual((self.home / harness / "gui-testing").resolve(), skill.resolve())

    def test_t3_delegation_skill_is_deployed_to_all_harnesses(self):
        self.configure("standalone")
        self.apply()
        skill = self.home / ".agents/skills/t3-delegation"
        self.assertTrue((skill / "SKILL.md").is_file())
        self.assertTrue((skill / "references/model-routing.md").is_file())
        for harness in [".claude/skills", ".codex/skills", ".pi/agent/skills"]:
            self.assertEqual((self.home / harness / "t3-delegation").resolve(), skill.resolve())
        for target in [".claude/CLAUDE.md", ".codex/AGENTS.md", ".gemini/AGENTS.md", ".pi/agent/AGENTS.md"]:
            self.assertIn("t3-delegation", (self.home / target).read_text())
        pi_agents = (self.home / ".pi/agent/AGENTS.md").read_text()
        self.assertIn("Local Pi delegation boundary", pi_agents)
        self.assertIn("Do not call `delegate_task` on public/cloud providers", pi_agents)
        self.assertIn("unless the user explicitly authorizes that specific cloud provider in this thread", pi_agents)
        table_models = [
            (cells[0].strip("` "), cells[1].strip("` "))
            for line in pi_agents.splitlines()
            if line.startswith("| `")
            for cells in [[part.strip() for part in line.strip("|").split("|")]]
        ]
        self.assertEqual(
            table_models,
            [("pi", "spark/GLM-5.3-Flash"), ("pi", "spark/Muse-Glimmer-1.5")],
        )
        self.assertIn("skip cloud routing in `references/model-routing.md`", (skill / "SKILL.md").read_text())
        self.assertIn("subordinate to Pi's local-only delegation boundary", (skill / "references/model-routing.md").read_text())
        for target in [".claude/CLAUDE.md", ".codex/AGENTS.md", ".gemini/AGENTS.md"]:
            text = (self.home / target).read_text()
            self.assertIn("claude-opus-5-6", text)
            self.assertIn("gemini-helium", text)
            self.assertNotIn("grok-4.6", text)
            self.assertNotIn("docs/model-guidance.md", text)

    def test_remote_hosts_skill_is_deployed_to_all_harnesses(self):
        self.configure("standalone")
        self.apply()
        skill = self.home / ".agents/skills/remote-hosts"
        self.assertTrue((skill / "SKILL.md").is_file())
        for harness in [".claude/skills", ".codex/skills", ".pi/agent/skills"]:
            self.assertEqual((self.home / harness / "remote-hosts").resolve(), skill.resolve())
        for target in [".claude/CLAUDE.md", ".codex/AGENTS.md", ".gemini/AGENTS.md", ".pi/agent/AGENTS.md"]:
            text = (self.home / target).read_text()
            self.assertIn("remote-hosts", text)
            self.assertIn("ControlMaster=auto", text)

    def test_repo_setup_skill_is_deployed_to_all_harnesses(self):
        self.configure("standalone")
        self.apply()
        skill = self.home / ".agents/skills/repo-setup"
        self.assertTrue((skill / "SKILL.md").is_file())
        self.assertTrue((skill / "references/baseline.md").is_file())
        for harness in [".claude/skills", ".codex/skills", ".pi/agent/skills"]:
            self.assertEqual((self.home / harness / "repo-setup").resolve(), skill.resolve())
        for target in [".claude/CLAUDE.md", ".codex/AGENTS.md", ".gemini/AGENTS.md", ".pi/agent/AGENTS.md"]:
            self.assertIn("repo-setup", (self.home / target).read_text())

    def test_antigravity_instructions_and_skills_preserve_local_state(self):
        self.configure("standalone")
        config_json = self.seed(".gemini/config/config.json", '{"plugins":{"swarm":{"enabled":true}}}\n')
        mcp_config = self.seed(".gemini/config/mcp_config.json", "{}\n")
        cli_settings = self.seed(".gemini/antigravity-cli/settings.json", '{"trustedWorkspaces":[]}\n')
        legacy_link = self.home / ".gemini/config/skills/pr-monitor"
        local_skill = self.home / ".gemini/config/skills/local-skill"
        legacy_link.parent.mkdir(parents=True, exist_ok=True)
        legacy_link.symlink_to("../../../.agents/skills/pr-monitor")
        local_skill.symlink_to("/opt/local-skill")
        self.apply()
        gemini_agents = self.home / ".gemini/AGENTS.md"
        codex_agents = self.home / ".codex/AGENTS.md"
        self.assertEqual(gemini_agents.read_bytes(), codex_agents.read_bytes())
        expected_skills = sorted(
            p.name for p in (ROOT / "home/dot_agents/skills").iterdir()
            if p.is_dir() and p.name != "reverse-engineer-anything"
        ) + ["gh-stack"]
        for skill in expected_skills:
            self.assertTrue((self.home / ".agents/skills" / skill / "SKILL.md").is_file(), f"missing skill {skill}")
        self.assertFalse((self.home / ".agents/skills/reverse-engineer-anything").exists())
        skills_json = json.loads((self.home / ".gemini/config/skills.json").read_text())
        self.assertEqual(skills_json, {"entries": [{"path": "~/.agents/skills"}]})
        self.assertFalse(legacy_link.exists() or legacy_link.is_symlink())
        self.assertTrue(local_skill.is_symlink())
        self.assertEqual(config_json.read_text(), '{"plugins":{"swarm":{"enabled":true}}}\n')
        self.assertEqual(mcp_config.read_text(), "{}\n")
        self.assertEqual(cli_settings.read_text(), '{"trustedWorkspaces":[]}\n')
        self.apply()
        self.chezmoi("verify", "--exclude", "scripts")

    def test_mbx_colima_and_hidden_display_scoping(self):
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
                    self.assertEqual(".config/mise/conf.d/mbx.toml" in managed, expect_mbx)
                    # Cargo's defaults don't depend on mbx, so Intel macOS gets them too.
                    self.assertEqual(".cargo/config.toml" in managed, tools_enabled)
                    self.assertEqual(".cargo" in managed, tools_enabled)
                    self.assertFalse(any("colima" in target for target in managed))
                    self.assertEqual(".local/share/hidden-display/hidden-display.m" in managed, expect_darwin)
                    self.assertEqual(".local/bin" in managed, expect_darwin)
                    self.assertNotIn(".local/bin/python3.cmd", managed)
                    if not expect_darwin:
                        self.assertNotIn(".local", managed)
                        self.assertNotIn(".local/share", managed)
                    rendered_build = self.chezmoi("execute-template", "-f", str(build_script)).stdout
                    self.assertEqual(bool(rendered_build.strip()), expect_darwin)
                    if tools_enabled:
                        cargo_body = self.chezmoi("cat", str(self.home / ".cargo/config.toml")).stdout
                        self.assertEqual(tomllib.loads(cargo_body), {"profile": {"dev": {"debug": 0}}})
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

    def test_mbx_declarative_settings_scoping_validation_and_init_survival(self):
        sh_script = ROOT / "home/.chezmoiscripts/run_onchange_after_08-configure-mbx.sh.tmpl"
        ps1_script = ROOT / "home/.chezmoiscripts/run_onchange_after_08-configure-mbx.ps1.tmpl"

        # Without [data.mbx], neither configure script renders on any platform.
        for platform, arch in [("darwin", "arm64"), ("linux", "amd64"), ("windows", "amd64")]:
            with self.subTest(unset_platform=platform):
                self.platform = platform
                self.arch = arch
                self.configure("standalone", bootstrap=True)
                self.assertEqual(self.chezmoi("execute-template", "-f", str(sh_script)).stdout.strip(), "")
                self.assertEqual(self.chezmoi("execute-template", "-f", str(ps1_script)).stdout.strip(), "")

        # Invalid [data.mbx] shapes fail fast during managed/init.
        self.platform = "darwin"
        self.arch = "arm64"
        invalid_cases = [
            ('mbx = false\n', "[data.mbx] must be a TOML table"),
            ('[data.mbx]\ncache_dir = ""\n', "non-empty single-line string"),
            ('[data.mbx]\ncache_dir = "a\\nb"\n', "non-empty single-line string"),
            ('[data.mbx]\n"target.evict_first" = []\n', "must not be empty"),
            ('[data.mbx]\n"target.evict_first" = ["a,b"]\n', "without commas or newlines"),
            ('[data.mbx]\n"gc.max_total_size" = "40GiB"\n[data.mbx.gc]\nmax_total_size = "30GiB"\n', "Duplicate mbx setting"),
            ('[data.mbx.remote]\ntoken = "secret"\n', "remote.token_file"),
            ('[data.mbx.linker.profiles]\ndev = "lld"\n', "nested table"),
        ]
        for extra, expected_err in invalid_cases:
            with self.subTest(invalid=expected_err):
                if extra.startswith("mbx ="):
                    self.configure("standalone")
                    self.config.write_text(self.config.read_text().replace("[data.modules]", extra + "[data.modules]"))
                else:
                    self.configure("standalone", extra=extra)
                res = self.chezmoi("managed", check=False)
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(expected_err, res.stderr)

        # Valid [data.mbx] survives chezmoi init and renders properly per platform.
        valid_extra = (
            '[data.mbx]\n'
            'cache_dir = "/Volumes/TestBuildVol/mbx"\n'
            'savings = "plain"\n'
            '[data.mbx.gc]\n'
            'max_total_size = "40GiB"\n'
            'auto = true\n'
            '[data.mbx.target]\n'
            'evict_first = [".t3/worktrees", ".claude/worktrees"]\n'
        )
        self.configure("standalone", bootstrap=True, extra=valid_extra)
        self.chezmoi("init")
        saved = tomllib.loads(self.config.read_text())["data"]["mbx"]
        self.assertEqual(saved["cache_dir"], "/Volumes/TestBuildVol/mbx")
        self.assertEqual(saved["gc"], {"max_total_size": "40GiB", "auto": True})
        self.assertEqual(saved["target"]["evict_first"], [".t3/worktrees", ".claude/worktrees"])

        rendered_darwin = self.chezmoi("execute-template", "-f", str(sh_script)).stdout
        self.assertIn("settings set -- 'cache_dir' '/Volumes/TestBuildVol/mbx'", rendered_darwin)
        self.assertIn("settings set -- 'gc.auto' 'true'", rendered_darwin)
        self.assertIn("settings set -- 'gc.max_total_size' '40GiB'", rendered_darwin)
        self.assertIn("settings set -- 'target.evict_first' '.t3/worktrees,.claude/worktrees'", rendered_darwin)
        self.assertIn("tmutil", rendered_darwin)

        # Intel macOS skips mbx scripts.
        self.arch = "amd64"
        self.assertEqual(self.chezmoi("execute-template", "-f", str(sh_script)).stdout.strip(), "")

        # Linux renders POSIX script without the macOS APFS volume check.
        self.platform = "linux"
        self.arch = "amd64"
        rendered_linux = self.chezmoi("execute-template", "-f", str(sh_script)).stdout
        self.assertIn("settings set -- 'gc.max_total_size' '40GiB'", rendered_linux)
        self.assertNotIn("tmutil", rendered_linux)

        # Windows renders pure-ASCII PowerShell base64 decoding (safe for non-ASCII & curly apostrophes on PS 5.1).
        self.platform = "windows"
        win_path = "D:\\O\u2019Brien\\mbx"
        self.configure("standalone", bootstrap=True, extra=f'[data.mbx]\ncache_dir = {json.dumps(win_path)}\n"gc.max_total_size" = "40GiB"\n')
        rendered_win = self.chezmoi("execute-template", "-f", str(ps1_script)).stdout
        self.assertTrue(rendered_win.isascii())
        self.assertIn(base64.b64encode(win_path.encode("utf-8")).decode("ascii"), rendered_win)
        self.assertIn("& $mbxBin settings set -- 'cache_dir' $val", rendered_win)
        self.assertIn(base64.b64encode(b"40GiB").decode("ascii"), rendered_win)

    def test_mbx_configure_script_execution_and_macos_volume_check(self):
        if os.name == "nt":
            return
        sh_script = ROOT / "home/.chezmoiscripts/run_onchange_after_08-configure-mbx.sh.tmpl"
        self.platform = "darwin"
        self.arch = "arm64"
        self.configure(
            "standalone",
            bootstrap=True,
            extra=(
                '[data.mbx]\n'
                'cache_dir = "/Volumes/TestBuildVol/mbx"\n'
                '"gc.max_total_size" = "40GiB"\n'
                '"target.evict_first" = [".t3/worktrees", ".claude/worktrees"]\n'
            ),
        )
        rendered = self.chezmoi("execute-template", "-f", str(sh_script)).stdout

        # 1. Fails cleanly when mbx is unavailable so chezmoi retries on next apply.
        empty_bin = self.base / "empty-bin"
        empty_bin.mkdir()
        missing_mbx = subprocess.run(
            ["bash"], input=rendered, text=True, capture_output=True,
            env={"HOME": str(self.home), "PATH": f"{empty_bin}:/usr/bin:/bin"},
        )
        self.assertNotEqual(missing_mbx.returncode, 0)
        self.assertIn("mbx not found", missing_mbx.stderr)

        # 2. Stub mbx + unmounted /Volumes/TestBuildVol: applies settings with MBX_CARGO_SHIM_MODE unset,
        #    warns non-blockingly about missing volume, and exits 0.
        bins = self.base / "bin"
        bins.mkdir()
        calls_file = self.base / "mbx-calls.jsonl"
        (bins / "mbx").write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "with open(os.environ['MBX_CALLS'], 'a') as f:\n"
            "    f.write(json.dumps({'args': sys.argv[1:], 'shim': os.environ.get('MBX_CARGO_SHIM_MODE')}) + '\\n')\n"
        )
        (bins / "mbx").chmod(0o755)
        (bins / "diskutil").write_text(
            "#!/usr/bin/env python3\n"
            "import plistlib, sys\n"
            "sys.stdout.buffer.write(plistlib.dumps({'APFSContainerReference': 'disk9'}))\n"
        )
        (bins / "diskutil").chmod(0o755)
        volumes = self.base / "Volumes"
        volumes.mkdir()
        base_env = {
            "HOME": str(self.home),
            "PATH": f"{bins}:{os.path.dirname(shutil.which('python3') or '/usr/bin/python3')}:/usr/bin:/bin",
            "MBX_CALLS": str(calls_file),
            "MBX_CARGO_SHIM_MODE": "1",
            "MBX_VOLUMES_ROOT": str(volumes),
        }
        res = subprocess.run(["bash"], input=rendered, text=True, capture_output=True, env=base_env)
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = [json.loads(line) for line in calls_file.read_text().splitlines()]
        self.assertEqual(
            [c["args"] for c in calls],
            [
                ["settings", "set", "--", "cache_dir", "/Volumes/TestBuildVol/mbx"],
                ["settings", "set", "--", "gc.max_total_size", "40GiB"],
                ["settings", "set", "--", "target.evict_first", ".t3/worktrees,.claude/worktrees"],
            ],
        )
        self.assertTrue(all(c["shim"] is None for c in calls))
        self.assertIn("is not a mounted filesystem", res.stderr)
        self.assertIn("diskutil apfs addVolume disk9 APFS TestBuildVol -quota 60GiB", res.stderr)

        # 3. Mounted-volume macOS checks: missing quota + missing TM exclusion + leftover snapshots warn non-blockingly;
        #    a healthy APFS volume with quota, [Excluded], and 0 snapshots prints no warnings.
        if Path("/dev").is_dir() and os.stat("/dev").st_dev != os.stat("/").st_dev:
            self.configure("standalone", bootstrap=True, extra='[data.mbx]\ncache_dir = "/Volumes/dev/mbx"\n')
            rendered_mounted = self.chezmoi("execute-template", "-f", str(sh_script)).stdout
            (bins / "diskutil").write_text(
                "#!/usr/bin/env python3\n"
                "import os, plistlib, sys\n"
                "healthy = os.environ.get('TEST_HEALTHY') == '1'\n"
                "if sys.argv[1:3] == ['info', '-plist']:\n"
                "    out = {'DeviceIdentifier': 'disk9s2', 'FilesystemType': 'apfs'}\n"
                "elif sys.argv[1:4] == ['apfs', 'list', '-plist']:\n"
                "    out = {'Containers': [{'Volumes': [{'DeviceIdentifier': 'disk9s2', 'CapacityQuota': 60 * 1024**3 if healthy else 0}]}]}\n"
                "elif sys.argv[1:4] == ['apfs', 'listSnapshots', '-plist']:\n"
                "    if os.environ.get('TEST_SNAP_FAIL') == '1':\n"
                "        raise SystemExit(1)\n"
                "    snaps = [] if healthy else [{'SnapshotName': 'com.apple.TimeMachine.2026-01-01-000000.local', 'SnapshotUUID': 'UUID-1'}]\n"
                "    out = {'Snapshots': snaps}\n"
                "else:\n"
                "    raise SystemExit(1)\n"
                "sys.stdout.buffer.write(plistlib.dumps(out))\n"
            )
            (bins / "diskutil").chmod(0o755)
            (bins / "tmutil").write_text(
                "#!/bin/sh\n"
                "if [ \"$TEST_HEALTHY\" = 1 ]; then echo '[Excluded]  /dev'; else echo '[Included]  /dev'; fi\n"
            )
            (bins / "tmutil").chmod(0o755)
            unhealthy = subprocess.run(
                ["bash"], input=rendered_mounted, text=True, capture_output=True,
                env=dict(base_env, MBX_VOLUMES_ROOT="/", TEST_HEALTHY="0"),
            )
            self.assertEqual(unhealthy.returncode, 0, unhealthy.stderr)
            self.assertIn("no APFS hard quota", unhealthy.stderr)
            self.assertIn("not excluded from Time Machine", unhealthy.stderr)
            self.assertIn("1 Time Machine snapshot(s) remain", unhealthy.stderr)
            self.assertIn("UUID-1", unhealthy.stderr)

            healthy = subprocess.run(
                ["bash"], input=rendered_mounted, text=True, capture_output=True,
                env=dict(base_env, MBX_VOLUMES_ROOT="/", TEST_HEALTHY="1"),
            )
            self.assertEqual(healthy.returncode, 0, healthy.stderr)
            self.assertEqual(healthy.stderr, "")

            snap_fail = subprocess.run(
                ["bash"], input=rendered_mounted, text=True, capture_output=True,
                env=dict(base_env, MBX_VOLUMES_ROOT="/", TEST_HEALTHY="1", TEST_SNAP_FAIL="1"),
            )
            self.assertEqual(snap_fail.returncode, 0, snap_fail.stderr)
            self.assertIn("could not inspect Time Machine snapshots", snap_fail.stderr)

        # Spotlight opt-out: run the embedded check against a temp directory that reports its own st_dev, so the marker
        # is never written to a real volume.
        check = rendered.split("<<'PY' || true\n", 1)[1].split("\nPY\n", 1)[0]
        check_file = self.base / "volume-check.py"
        check_file.write_text(
            "import os, sys, types\n"
            "real_stat, vol = os.stat, sys.argv.pop()\n"
            "def fake_stat(path, *args, **kwargs):\n"
            "    st = real_stat(path, *args, **kwargs)\n"
            "    return types.SimpleNamespace(st_mode=st.st_mode, st_dev=-1) if path == vol else st\n"
            "os.stat = fake_stat\n" + check + "\n"
        )
        (bins / "diskutil").write_text(
            "#!/usr/bin/env python3\n"
            "import plistlib, sys\n"
            "out = {'DeviceIdentifier': 'disk9s2', 'FilesystemType': 'apfs', 'Snapshots': [],\n"
            "       'Containers': [{'Volumes': [{'DeviceIdentifier': 'disk9s2', 'CapacityQuota': 60 * 1024**3}]}]}\n"
            "sys.stdout.buffer.write(plistlib.dumps(out))\n"
        )
        (bins / "diskutil").chmod(0o755)
        (bins / "tmutil").write_text("#!/bin/sh\necho '[Excluded]'\n")
        (bins / "tmutil").chmod(0o755)
        (bins / "mdutil").write_text("#!/bin/sh\nprintf '%s:\\n\\t%s\\n' \"$2\" \"$TEST_MDUTIL\"\n")
        (bins / "mdutil").chmod(0o755)
        vol = volumes / "TestBuildVol"
        marker = vol / ".metadata_never_index"

        def run_volume_check(status):
            res = subprocess.run(
                [sys.executable, str(check_file), "/Volumes/TestBuildVol/mbx", str(vol)],
                text=True, capture_output=True, env=dict(base_env, TEST_MDUTIL=status),
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            return res.stderr

        (vol / "mbx").mkdir(parents=True)
        (vol / ".fseventsd").mkdir()
        self.assertEqual(run_volume_check("Indexing disabled."), "")
        self.assertTrue(marker.is_file())
        self.assertEqual(run_volume_check("Indexing and searching disabled."), "")
        for status in ("Indexing enabled.", "Index is read-only."):
            stderr = run_volume_check(status)
            self.assertIn(f"sudo mdutil -i off {vol} && sudo mdutil -X {vol}", stderr)
            self.assertIn("next mount or restart", stderr)

        # A volume that also holds other files keeps Spotlight.
        marker.unlink()
        (vol / "Documents").mkdir()
        self.assertEqual(run_volume_check("Indexing enabled."), "")
        self.assertFalse(marker.exists())

        # 4. When real mbx binary is installed locally, verify end-to-end config.toml write, 0600 mode, and preservation.
        real_mbx = None
        if shutil.which("mise"):
            probe = subprocess.run(["mise", "which", "mbx"], text=True, capture_output=True)
            if probe.returncode == 0 and probe.stdout.strip():
                real_mbx = probe.stdout.strip()
        if not real_mbx:
            cand = shutil.which("mbx")
            if cand and "mise/shims" not in cand:
                real_mbx = cand
        if real_mbx and os.uname().sysname == "Darwin":
            real_home = self.base / "real-mbx-home"
            cfg = real_home / "Library/Application Support/mbx/config.toml"
            cfg.parent.mkdir(parents=True)
            cfg.write_text('# keep comment\nsavings = "plain"\n')
            cfg.chmod(0o600)
            real_env = dict(base_env, HOME=str(real_home), PATH=f"{os.path.dirname(real_mbx)}:{base_env['PATH']}")
            real_res = subprocess.run(["bash"], input=rendered, text=True, capture_output=True, env=real_env)
            self.assertEqual(real_res.returncode, 0, real_res.stderr)
            self.assertEqual(cfg.stat().st_mode & 0o777, 0o600)
            text = cfg.read_text()
            self.assertIn("# keep comment", text)
            parsed = tomllib.loads(text)
            self.assertEqual(parsed["savings"], "plain")
            self.assertEqual(parsed["cache_dir"], "/Volumes/TestBuildVol/mbx")
            self.assertEqual(parsed["gc"]["max_total_size"], "40GiB")
            self.assertEqual(parsed["target"]["evict_first"], [".t3/worktrees", ".claude/worktrees"])

        # 5. Shared agent instructions include the Cargo guidance.
        claude_md = self.chezmoi("cat", str(self.home / ".claude/CLAUDE.md")).stdout
        self.assertIn("CARGO_TARGET_DIR", claude_md)

    def test_claude_settings_creates_private_file_when_absent(self):
        self.configure()
        self.apply()
        settings = self.home / ".claude/settings.json"
        self.assertTrue(settings.exists())
        if os.name != "nt":
            self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
        text = settings.read_text()
        self.assertEqual(json.loads(text), {"autoCompactWindow": 1000000, "switchModelsOnFlag": False})
        self.assertIs(type(json.loads(text)["autoCompactWindow"]), int)
        self.assertTrue(text.endswith("}\n"))
        self.assertFalse(text.endswith("\n\n"))
        first = settings.read_bytes()
        self.apply()
        self.assertEqual(settings.read_bytes(), first)
        self.assertEqual(self.chezmoi("diff", str(settings)).stdout, "")
        self.chezmoi("verify", str(settings))

    def test_claude_settings_merge_preserves_local_settings(self):
        self.configure("standalone")
        settings = self.seed(
            ".claude/settings.json",
            json.dumps(
                {
                    "model": "opus[1m]",
                    "effortLevel": "high",
                    "autoCompactWindow": 400000,
                    "switchModelsOnFlag": True,
                    "env": {"KEEP_ME": "yes"},
                    "modelSettings": {"claude-haiku-5-5": {"autoCompactWindow": 200000}},
                    "enabledPlugins": {"rust-analyzer-lsp@claude-plugins-official": True},
                },
                indent=2,
            )
            + "\n",
        )
        self.apply()
        data = json.loads(settings.read_text())
        self.assertEqual(data["model"], "opus[1m]")
        self.assertEqual(data["effortLevel"], "high")
        self.assertEqual(data["autoCompactWindow"], 1000000)
        self.assertIs(type(data["autoCompactWindow"]), int)
        self.assertIs(data["switchModelsOnFlag"], False)
        self.assertEqual(data["env"], {"KEEP_ME": "yes"})
        self.assertEqual(data["modelSettings"], {"claude-haiku-5-5": {"autoCompactWindow": 200000}})
        self.assertEqual(data["enabledPlugins"], {"rust-analyzer-lsp@claude-plugins-official": True})
        if os.name != "nt":
            self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.chezmoi("diff", str(settings)).stdout, "")
        self.chezmoi("verify", str(settings))

    def test_claude_settings_keeps_compliant_file_byte_for_byte(self):
        self.configure()
        original = '{"switchModelsOnFlag":false,"model":"opus[1m]","autoCompactWindow":1000000,"env":{"Z":"1"}}'
        settings = self.seed(".claude/settings.json", original)
        self.apply()
        self.assertEqual(settings.read_text(), original)

    def test_claude_settings_replaces_non_compliant_values_and_tolerates_non_object_root(self):
        self.configure()
        settings = self.home / ".claude/settings.json"
        for initial in [
            '{"model": "opus[1m]"}\n',
            '{"model": "opus[1m]", "autoCompactWindow": null}\n',
            '{"model": "opus[1m]", "autoCompactWindow": "1000000"}\n',
            '{"model": "opus[1m]", "autoCompactWindow": 1000000.5}\n',
            '{"model": "opus[1m]", "autoCompactWindow": true}\n',
            '{"model": "opus[1m]", "switchModelsOnFlag": false}\n',
            '{"model": "opus[1m]", "autoCompactWindow": 1000000}\n',
            '{"model": "opus[1m]", "autoCompactWindow": 1000000, "switchModelsOnFlag": true}\n',
            '{"model": "opus[1m]", "autoCompactWindow": 1000000, "switchModelsOnFlag": null}\n',
            '{"model": "opus[1m]", "autoCompactWindow": 1000000, "switchModelsOnFlag": "false"}\n',
            '{"model": "opus[1m]", "autoCompactWindow": 1000000, "switchModelsOnFlag": 0}\n',
        ]:
            with self.subTest(initial=initial):
                self.seed(".claude/settings.json", initial)
                self.apply()
                data = json.loads(settings.read_text())
                self.assertEqual(data["model"], "opus[1m]")
                self.assertEqual(data["autoCompactWindow"], 1000000)
                self.assertIs(type(data["autoCompactWindow"]), int)
                self.assertIs(data["switchModelsOnFlag"], False)

        non_object = '["unexpected"]\n'
        self.seed(".claude/settings.json", non_object)
        self.apply()
        self.assertEqual(settings.read_text(), non_object)
        self.assertTrue((self.home / ".gitconfig").exists())

    def test_claude_settings_respects_agents_module_and_all_platforms(self):
        self.configure(modules={"agents": False})
        existing = '{"model": "local"}\n'
        settings = self.seed(".claude/settings.json", existing)
        self.apply()
        self.assertEqual(settings.read_text(), existing)

        for platform, profile in [("darwin", "standalone"), ("linux", "omarchy"), ("windows", "standalone")]:
            with self.subTest(platform=platform, profile=profile):
                self.platform = platform
                self.configure(profile)
                managed = self.chezmoi("managed").stdout.splitlines()
                self.assertIn(".claude/settings.json", managed)

    def test_codex_config_creates_private_file(self):
        github_id = "connector_76869538009648d5b282a4bb21c3d157"
        expected = (
            "model_context_window = 872000\n\n"
            f"[apps.{github_id}]\n"
            "enabled = false\n"
        )
        self.configure("standalone")
        config = self.home / ".codex/config.toml"
        self.apply()
        self.assertEqual(config.read_text(), expected)
        parsed = tomllib.loads(config.read_text())
        self.assertIs(type(parsed["model_context_window"]), int)
        self.assertEqual(parsed["model_context_window"], 872000)
        self.assertIs(type(parsed["apps"][github_id]["enabled"]), bool)
        self.assertFalse(parsed["apps"][github_id]["enabled"])
        if os.name != "nt":
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        first = config.read_bytes()
        self.apply()
        self.assertEqual(config.read_bytes(), first)
        self.assertEqual(self.chezmoi("diff", str(config)).stdout, "")
        self.chezmoi("verify", str(config))

        # Whitespace-only existing config renders cleanly without blank padding.
        self.seed(".codex/config.toml", "   \n\n")
        self.chezmoi("apply", str(config))
        self.assertEqual(config.read_text(), expected)
        self.chezmoi("verify", str(config))

    def test_codex_config_merges_and_preserves_local_tables_and_sibling_keys(self):
        github_id = "connector_76869538009648d5b282a4bb21c3d157"
        self.configure()
        config = self.home / ".codex/config.toml"

        # 1. Additive splice when both managed keys are missing preserves comments and layout.
        local = (
            '# Keep local formatting\nmodel = "gpt-6.3-astra"\n\n'
            '[features]\napps = true\n\n'
            '[plugins."sample@official"]\nenabled = true\n\n'
            '[mcp_servers.local]\ncommand = "local-server"\n\n'
            '[desktop]\ntheme = "dark"\n\n'
            '[projects."/tmp/demo"]\ntrust_level = "trusted"\n\n'
            '[tui]\nnotifications = true\n'
        )
        self.seed(".codex/config.toml", local)
        self.chezmoi("apply", str(config))
        self.assertEqual(
            config.read_text(),
            f"model_context_window = 872000\n{local}\n[apps.{github_id}]\nenabled = false\n",
        )
        self.assertEqual(self.chezmoi("diff", str(config)).stdout, "")
        self.chezmoi("verify", str(config))

        # 2. Adding only the GitHub connector to an existing config without trailing newline.
        no_newline = 'model_context_window = 872000\n# comment\n[features]\napps = true'
        self.seed(".codex/config.toml", no_newline)
        self.chezmoi("apply", str(config))
        self.assertEqual(
            config.read_text(),
            f"{no_newline}\n\n[apps.{github_id}]\nenabled = false\n",
        )
        self.chezmoi("verify", str(config))

        # 3. Adding only model_context_window when the connector is already disabled.
        only_connector = f'# comment\n[apps.{github_id}]\nenabled = false\n'
        self.seed(".codex/config.toml", only_connector)
        self.chezmoi("apply", str(config))
        self.assertEqual(config.read_text(), f"model_context_window = 872000\n{only_connector}")
        self.chezmoi("verify", str(config))

        # 4. Merging into existing [apps.*] tables and sibling keys under the GitHub connector.
        with_apps = (
            'model_auto_compact_token_limit = 200000\n'
            + local
            + '\n[apps.connector_other]\nenabled = true\n\n'
            + f'[apps.{github_id}]\ncustom_setting = "keep"\n'
        )
        self.seed(".codex/config.toml", with_apps)
        self.chezmoi("apply", str(config))
        merged = tomllib.loads(config.read_text())
        self.assertIs(type(merged["model_context_window"]), int)
        self.assertEqual(merged["model_context_window"], 872000)
        self.assertEqual(merged["model_auto_compact_token_limit"], 200000)
        self.assertEqual(merged["features"], {"apps": True})
        self.assertEqual(merged["plugins"], {"sample@official": {"enabled": True}})
        self.assertEqual(merged["mcp_servers"], {"local": {"command": "local-server"}})
        self.assertEqual(merged["desktop"], {"theme": "dark"})
        self.assertEqual(merged["projects"], {"/tmp/demo": {"trust_level": "trusted"}})
        self.assertEqual(merged["tui"], {"notifications": True})
        self.assertEqual(merged["apps"]["connector_other"], {"enabled": True})
        self.assertEqual(merged["apps"][github_id], {"enabled": False, "custom_setting": "keep"})
        self.assertIs(type(merged["apps"][github_id]["enabled"]), bool)
        self.assertEqual(self.chezmoi("diff", str(config)).stdout, "")
        self.chezmoi("verify", str(config))

        # 5. Inline [apps] table, UTF-8 BOM + comment splice, and CRLF multiline strings.
        inline_apps = 'model_context_window = 872000\napps = { connector_other = { enabled = true } }\n'
        self.seed(".codex/config.toml", inline_apps)
        self.chezmoi("apply", str(config))
        parsed = tomllib.loads(config.read_text())
        self.assertIs(type(parsed["model_context_window"]), int)
        self.assertEqual(parsed["model_context_window"], 872000)
        self.assertEqual(parsed["apps"]["connector_other"], {"enabled": True})
        self.assertIs(type(parsed["apps"][github_id]["enabled"]), bool)
        self.assertFalse(parsed["apps"][github_id]["enabled"])
        self.chezmoi("verify", str(config))

        bom_body = '# keep BOM comment\nmodel = "gpt-6.3-astra"\n'
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_bytes(("\ufeff" + bom_body).encode("utf-8"))
        self.chezmoi("apply", str(config))
        bom_text = config.read_bytes().decode("utf-8")
        self.assertEqual(
            bom_text,
            f"\ufeffmodel_context_window = 872000\n{bom_body}\n[apps.{github_id}]\nenabled = false\n",
        )
        bom_parsed = tomllib.loads(bom_text.removeprefix("\ufeff"))
        self.assertEqual(bom_parsed["model_context_window"], 872000)
        self.assertEqual(bom_parsed["model"], "gpt-6.3-astra")
        self.assertFalse(bom_parsed["apps"][github_id]["enabled"])
        self.chezmoi("verify", str(config))

        crlf_multiline = (
            "[apps.connector_other]\r\n"
            "enabled = true\r\n"
            "[mcp_servers.local.env]\r\n"
            'VALUE = """\r\none\r\ntwo\r\n"""\r\n'
            "LITERAL = '''\r\nalpha\r\nbeta\r\n'''\r\n"
            'ESCAPED = "a\\r\\nb"\r\n'
        )
        expected_env = tomllib.loads(crlf_multiline)["mcp_servers"]["local"]["env"]
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_bytes(crlf_multiline.encode("utf-8"))
        self.chezmoi("apply", str(config))
        crlf_parsed = tomllib.loads(config.read_text())
        self.assertEqual(crlf_parsed["mcp_servers"]["local"]["env"], expected_env)
        self.assertEqual(crlf_parsed["apps"]["connector_other"], {"enabled": True})
        self.assertFalse(crlf_parsed["apps"][github_id]["enabled"])
        self.assertEqual(crlf_parsed["model_context_window"], 872000)
        self.chezmoi("verify", str(config))

    def test_codex_config_replaces_non_compliant_values(self):
        github_id = "connector_76869538009648d5b282a4bb21c3d157"
        self.configure()
        config = self.home / ".codex/config.toml"
        base = (
            'model_auto_compact_token_limit = 200000\n'
            'model = "gpt-6.3-astra"\n'
            '[features]\napps = true\n'
            '[mcp_servers.local]\ncommand = "local-server"\n'
        )

        # Non-compliant model_context_window values (wrong int, float, string, bool, array, table).
        for label, prefix in [
            ("wrong_int", "model_context_window = 272000\n"),
            ("float", "model_context_window = 872000.0\n"),
            ("string", 'model_context_window = "872000"\n'),
            ("bool", "model_context_window = false\n"),
            ("array", "model_context_window = [872000]\n"),
            ("table", "[model_context_window]\nvalue = 872000\n"),
        ]:
            with self.subTest(window=label):
                body = (
                    f"{base}\n{prefix}" if label == "table" else f"{prefix}{base}"
                ) + f"\n[apps.{github_id}]\nenabled = false\n"
                self.seed(".codex/config.toml", body)
                self.chezmoi("apply", str(config))
                merged = tomllib.loads(config.read_text())
                window = merged.pop("model_context_window")
                apps = merged.pop("apps")
                self.assertIs(type(window), int)
                self.assertEqual(window, 872000)
                self.assertEqual(apps, {github_id: {"enabled": False}})
                self.assertEqual(merged, tomllib.loads(base))
                self.chezmoi("verify", str(config))

        # Non-compliant enabled values preserve sibling keys and other apps.
        for label, enabled_snippet in [
            ("true", "enabled = true\n"),
            ("string_false", 'enabled = "false"\n'),
            ("int_zero", "enabled = 0\n"),
            ("array", "enabled = [false]\n"),
            ("subtable", f"[apps.{github_id}.enabled]\nflag = false\n"),
        ]:
            with self.subTest(enabled=label):
                body = (
                    "model_context_window = 872000\n"
                    + base
                    + "\n[apps.connector_other]\nenabled = true\n"
                    + f"\n[apps.{github_id}]\ncustom = \"keep\"\n"
                    + enabled_snippet
                )
                self.seed(".codex/config.toml", body)
                self.chezmoi("apply", str(config))
                merged = tomllib.loads(config.read_text())
                self.assertIs(type(merged["apps"][github_id]["enabled"]), bool)
                self.assertFalse(merged["apps"][github_id]["enabled"])
                self.assertEqual(merged["apps"][github_id]["custom"], "keep")
                self.assertEqual(merged["apps"]["connector_other"], {"enabled": True})
                self.assertEqual(merged["features"], {"apps": True})
                self.chezmoi("verify", str(config))

        # Non-map apps values (scalar or array of tables) are replaced cleanly.
        for label, apps_snippet in [
            ("string", 'apps = "disabled"\n'),
            ("bool", "apps = false\n"),
            ("int", "apps = 0\n"),
            ("array_of_tables", "[[apps]]\nname = \"old\"\n"),
        ]:
            with self.subTest(apps=label):
                body = (
                    f"{base}\n{apps_snippet}"
                    if label == "array_of_tables"
                    else f"model_context_window = 872000\n{apps_snippet}{base}"
                )
                self.seed(".codex/config.toml", body)
                self.chezmoi("apply", str(config))
                merged = tomllib.loads(config.read_text())
                self.assertIs(type(merged["model_context_window"]), int)
                self.assertEqual(merged["model_context_window"], 872000)
                self.assertEqual(merged["apps"], {github_id: {"enabled": False}})
                self.assertIs(type(merged["apps"][github_id]["enabled"]), bool)
                self.assertEqual(merged["features"], {"apps": True})
                self.chezmoi("verify", str(config))

        # Non-map connector values under [apps] are replaced while keeping sibling apps.
        for label, connector_snippet in [
            ("string", f'[apps]\n{github_id} = "off"\n[apps.connector_other]\nenabled = true\n'),
            ("bool", f"[apps]\n{github_id} = false\n[apps.connector_other]\nenabled = true\n"),
            ("array_of_tables", f"[apps.connector_other]\nenabled = true\n[[apps.{github_id}]]\nenabled = false\n"),
        ]:
            with self.subTest(connector=label):
                self.seed(".codex/config.toml", f"model_context_window = 872000\n{base}\n{connector_snippet}")
                self.chezmoi("apply", str(config))
                merged = tomllib.loads(config.read_text())
                self.assertEqual(merged["apps"]["connector_other"], {"enabled": True})
                self.assertEqual(merged["apps"][github_id], {"enabled": False})
                self.assertIs(type(merged["apps"][github_id]["enabled"]), bool)
                self.chezmoi("verify", str(config))

    def test_codex_config_preserves_compliant_file_byte_for_byte(self):
        github_id = "connector_76869538009648d5b282a4bb21c3d157"
        self.configure()
        original = (
            '# Custom header comment\n'
            'model = "gpt-6.3-astra"\n'
            'model_context_window = 872_000  # keep underscore literal\n\n'
            '[features]\n'
            'apps = true\n\n'
            f'[apps.{github_id}]\n'
            '# Keep comment and key order\n'
            'custom = "keep"\n'
            'enabled = false'
        )
        config = self.home / ".codex/config.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_bytes(original.encode("utf-8"))
        self.chezmoi("apply", str(config))
        self.assertEqual(config.read_bytes(), original.encode("utf-8"))
        if os.name != "nt":
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.chezmoi("diff", str(config)).stdout, "")
        self.chezmoi("verify", str(config))

    def test_codex_config_respects_agents_module(self):
        github_id = "connector_76869538009648d5b282a4bb21c3d157"
        self.configure(modules={"agents": False})
        existing = f"model_context_window = 272000\n[apps.{github_id}]\nenabled = true\n"
        config = self.seed(".codex/config.toml", existing)
        self.apply()
        self.assertEqual(config.read_text(), existing)

        for platform, profile in [("darwin", "standalone"), ("linux", "omarchy"), ("windows", "standalone")]:
            with self.subTest(platform=platform, profile=profile):
                self.platform = platform
                self.configure(profile)
                managed = self.chezmoi("managed").stdout.splitlines()
                self.assertIn(".codex/config.toml", managed)

    def test_macos_sqlite_backups_and_tm_exclusions_scoping(self):
        script_09 = ROOT / "home/.chezmoiscripts/run_onchange_after_09-load-sqlite-backup-agent-darwin.sh.tmpl"
        script_10 = ROOT / "home/.chezmoiscripts/run_onchange_after_10-configure-timemachine-darwin.sh.tmpl"
        targets = (
            ".config/timemachine/exclusions.toml",
            ".local/bin/backup-sqlite-dbs.sh",
            ".local/bin/tm-exclusions",
            "Library/LaunchAgents/io.kelch.sqlite-daily-backup.plist",
        )

        for platform in ("darwin", "linux", "windows"):
            for tools, runtimes in ((False, False), (True, False), (True, True)):
                for bootstrap in (False, True):
                    with self.subTest(platform=platform, tools=tools, runtimes=runtimes, bootstrap=bootstrap):
                        self.platform = platform
                        self.configure(
                            "standalone",
                            bootstrap=bootstrap,
                            modules={"tools": tools, "runtimes": runtimes, "tools-re": False},
                        )
                        managed = self.chezmoi("managed").stdout.splitlines()
                        expect_files = platform == "darwin" and tools
                        expect_local_bin = (platform == "darwin" and tools) or (platform == "windows" and runtimes)
                        for target in targets:
                            self.assertEqual(target in managed, expect_files)
                        self.assertEqual("Library" in managed, expect_files)
                        self.assertEqual(".local/bin" in managed, expect_local_bin)

                        expect_scripts = expect_files and bootstrap
                        for script in (script_09, script_10):
                            body = self.chezmoi("execute-template", "-f", str(script)).stdout
                            self.assertEqual(bool(body.strip()), expect_scripts)

        # Verify darwin apply permissions, idempotency, and private_Library (0700).
        self.platform = "darwin"
        self.configure("standalone", bootstrap=True)
        self.apply()
        if os.name != "nt":
            self.assertEqual((self.home / "Library").stat().st_mode & 0o777, 0o700)
            self.assertEqual((self.home / ".local/bin/backup-sqlite-dbs.sh").stat().st_mode & 0o777, 0o755)
            self.assertEqual((self.home / ".local/bin/tm-exclusions").stat().st_mode & 0o777, 0o755)
        self.assertEqual(self.chezmoi("diff", "--exclude", "scripts").stdout, "")
        self.chezmoi("verify", "--exclude", "scripts")

    def test_windows_terminal_disables_visual_studio_profile_source(self):
        target = "AppData/Local/Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json"
        for platform, terminal in [
            ("windows", True),
            ("windows", False),
            ("darwin", True),
            ("linux", True),
        ]:
            with self.subTest(platform=platform, terminal=terminal):
                self.platform = platform
                self.configure("standalone", modules={"terminal": terminal})
                managed = self.chezmoi("managed").stdout.splitlines()
                self.assertEqual(target in managed, platform == "windows" and terminal)

        self.platform = "windows"
        self.configure("standalone")
        settings = self.home / target
        self.apply()
        data = json.loads(settings.read_text())
        disabled = data.get("disabledProfileSources")
        self.assertIsInstance(disabled, list)
        self.assertIn("Windows.Terminal.VisualStudio", disabled)
        sources = [profile.get("source") for profile in data["profiles"]["list"]]
        self.assertNotIn("Windows.Terminal.VisualStudio", sources)
        self.assertEqual(self.chezmoi("diff", str(settings)).stdout, "")
        self.chezmoi("verify", str(settings))


if __name__ == "__main__":
    unittest.main()
