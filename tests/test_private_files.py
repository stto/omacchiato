"""Logs and control files live in the user's own folders, not in /tmp."""
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class Home(unittest.TestCase):
    """A sandbox HOME, so a script touches nothing on this Mac."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.state = self.home / ".local" / "state" / "omacchiato"
        self.logs = self.home / "Library" / "Logs" / "omacchiato"

    def run_script(self, name, *args):
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        subprocess.run([str(REPO / "bin" / name), *args], env=env, check=True,
                       capture_output=True, timeout=60)

    def assertPrivate(self, folder):
        self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700, folder)


class PopupTests(Home):
    def test_popup_writes_its_command_into_a_private_folder(self):
        self.run_script("omacchiato-popup", "clock")
        self.assertEqual((self.state / "bar-popup").read_text(), "clock\n")
        self.assertPrivate(self.state)

    def test_popup_closes_an_existing_folder_to_other_accounts(self):
        self.state.mkdir(parents=True, mode=0o755)
        self.run_script("omacchiato-popup", "clock")
        self.assertPrivate(self.state)

class LogTests(Home):
    def fake_omni(self, body):
        omni = self.home / ".local" / "bin" / "omacchiato-omni"
        omni.parent.mkdir(parents=True)
        omni.write_text("#!/bin/sh\n" + body + "\n")
        omni.chmod(0o755)

    def test_workspace_step_logs_under_library_logs(self):
        self.fake_omni("echo ok")
        self.run_script("omacchiato-ws", "next")
        self.assertIn("op=next resp='ok'", (self.logs / "ws.log").read_text())
        self.assertPrivate(self.logs)

    def test_workspace_log_is_one_private_line_per_step(self):
        self.fake_omni("printf 'first\\nsecond\\n'")
        self.run_script("omacchiato-ws", "next")
        log = self.logs / "ws.log"
        self.assertEqual(len(log.read_text().splitlines()), 1)
        self.assertEqual(stat.S_IMODE(os.stat(log).st_mode), 0o600)

    def test_collapse_tells_the_bar_through_the_private_folder(self):
        displays = '{"result":{"payload":{"displays":[{}],"windows":[]}}}'
        self.fake_omni(f"echo '{displays}'")
        self.run_script("omacchiato-ws-collapse", "collapse")
        self.assertTrue((self.state / "bar-moved").is_file())
        self.assertPrivate(self.state)


class ThemeLogTests(Home):
    def test_theme_set_logs_under_library_logs(self):
        # a copy of the script beside a theme with no wallpaper
        (self.home / "repo" / "bin").mkdir(parents=True)
        script = self.home / "repo" / "bin" / "theme-set"
        script.write_text((REPO / "bin" / "theme-set").read_text())
        script.chmod(0o755)
        theme = self.home / "repo" / "themes" / "sandbox"
        theme.mkdir(parents=True)
        (theme / "colors.toml").write_text('background = "#101010"\nforeground = "#eeeeee"\n')
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        subprocess.run([str(script), "sandbox"], env=env, check=True, capture_output=True, timeout=60)
        self.assertIn("applying sandbox", (self.logs / "theme.log").read_text())
        self.assertPrivate(self.logs)
        self.assertPrivate(self.state)

class KarabinerTests(Home):
    def setUp(self):
        super().setUp()
        self.config = self.home / ".config" / "karabiner" / "karabiner.json"
        self.config.parent.mkdir(parents=True)

    def test_move_paths_repoints_the_cheatsheet_key_in_an_edited_config(self):
        self.config.write_text(json.dumps({"mine": 1, "to": "/usr/bin/touch /tmp/omacchiato-bar-cheatsheet"}))
        self.run_script("omacchiato-karabiner-omniwm", "move-paths")
        self.assertEqual(json.loads(self.config.read_text()), {
            "mine": 1, "to": "/usr/bin/touch ~/.local/state/omacchiato/bar-cheatsheet"})

    def test_move_paths_leaves_a_symlinked_config_a_symlink(self):
        target = self.home / "dotfiles.json"
        target.write_text('{"to": "/usr/bin/touch /tmp/omacchiato-bar-cheatsheet"}')
        self.config.symlink_to(target)
        self.run_script("omacchiato-karabiner-omniwm", "move-paths")
        self.assertTrue(self.config.is_symlink())
        self.assertNotIn("/tmp/", target.read_text())


class NoSharedTmpTests(unittest.TestCase):
    def test_nothing_shipped_uses_a_fixed_name_in_tmp(self):
        # these two only delete what older installs left there, and the
        # karabiner script rewrites the old path
        cleanup = {"uninstall.sh", "migrate-omacosy.sh", "bin/omacchiato-karabiner-omniwm"}
        files = subprocess.run(["git", "ls-files", "-z", "bin", "helper", "config", "*.sh", "docs/reel/*.sh"],
                               cwd=REPO, check=True, capture_output=True, text=True).stdout.split("\0")
        found = []
        for name in filter(None, files):
            if name in cleanup:
                continue
            text = (REPO / name).read_text(errors="ignore")
            found += [f"{name}:{n}" for n, line in enumerate(text.splitlines(), 1)
                      if "/tmp/omacchiato" in line]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
