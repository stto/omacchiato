"""bin/omacchiato-lid-rule, with a fake sudo, visudo and install."""
import os
import pty
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "omacchiato-lid-rule"

# While sudo waits for the password, a process of the same user rewrites
# every temp file that the command names.
SUDO = """#!/bin/sh
for arg in "$@"; do
  case "$arg" in
    "$SANDBOX"/bin/*) ;;
    "$SANDBOX"/*|/tmp/*|/var/folders/*)
      [ -f "$arg" ] && echo 'ALL ALL=(ALL) NOPASSWD: ALL' > "$arg" ;;
  esac
done
exec "$@"
"""


class LidRule(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.sandbox = Path(directory.name)
        self.rule = self.sandbox / "sudoers"
        self.root_home = self.sandbox / "root"
        self.bin = self.sandbox / "bin"
        for folder in (self.root_home, self.bin, self.sandbox / "tmp"):
            folder.mkdir()
        self.fake("sudo", SUDO)
        # visudo -cf <file>: note which file root checked
        self.fake("visudo", '#!/bin/sh\necho "$2" > "$SANDBOX/checked"\n')
        # install -m 0440 -o root -g wheel <from> <to>
        self.fake("install", '#!/bin/sh\ncp "$7" "$8"\n')
        text = SCRIPT.read_text()
        for real, stand_in in (
            ("/etc/sudoers.d/omacchiato-keep-awake", self.rule),
            ("/private/var/root", self.root_home),
            ("/usr/sbin/visudo", self.bin / "visudo"),
            ("/usr/bin/install", self.bin / "install"),
        ):
            self.assertIn(real, text)
            text = text.replace(real, str(stand_in))
        self.script = self.sandbox / "omacchiato-lid-rule"
        self.script.write_text(text)

    def fake(self, name, body):
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)

    def run_script(self, *args, terminal=True):
        env = dict(os.environ, SANDBOX=str(self.sandbox), TMPDIR=str(self.sandbox / "tmp"),
                   PATH=f"{self.bin}:{os.environ['PATH']}")
        stdin = subprocess.DEVNULL
        if terminal:
            master, stdin = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, stdin)
        return subprocess.run(["bash", str(self.script), *args], env=env, stdin=stdin,
                              capture_output=True, text=True, timeout=30)

    def approved_rule(self):
        user = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
        return (f"{user} ALL=(root) NOPASSWD: /usr/bin/pmset -a disablesleep 0, "
                "/usr/bin/pmset -a disablesleep 1\n")

    def test_the_script_is_executable(self):
        # install.sh and uninstall.sh run it by path
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_installs_the_approved_rule_when_temp_files_are_swapped(self):
        result = self.run_script("install")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.rule.read_text(), self.approved_rule())
        checked = Path((self.sandbox / "checked").read_text().strip())
        self.assertEqual(checked.parent, self.root_home, "root checked a file the user can reach")
        self.assertEqual(list(self.root_home.iterdir()), [], "the root temp file stays behind")

    def test_installs_nothing_when_visudo_refuses_the_rule(self):
        self.fake("visudo", "#!/bin/sh\nexit 1\n")
        self.assertNotEqual(self.run_script("install").returncode, 0)
        self.assertFalse(self.rule.exists())
        self.assertEqual(list(self.root_home.iterdir()), [])

    def test_leaves_the_rule_out_with_no_terminal(self):
        result = self.run_script("install", terminal=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no terminal", result.stderr)
        self.assertFalse(self.rule.exists())


if __name__ == "__main__":
    unittest.main()
