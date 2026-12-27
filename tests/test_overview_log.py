"""What the overview writes to its log when you type in it."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "helper" / "overview.swift"


@unittest.skipUnless(shutil.which("swiftc"), "needs swiftc")
class KeyLog(unittest.TestCase):
    def lines(self, codes):
        # the overview is one AppKit program, so compile only this function
        function = re.search(r"^func keyLogLine\(.*?^}\n", SOURCE.read_text(), re.M | re.S)
        self.assertIsNotNone(function, "keyLogLine is missing from overview.swift")
        calls = "".join(f'print(keyLogLine({code}, shown: ["2"]))\n' for code in codes)
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "main.swift"
            program.write_text(function[0] + calls)
            binary = Path(directory) / "key-log"
            subprocess.run(["swiftc", "-o", str(binary), str(program)], check=True,
                           capture_output=True, timeout=120)
            return subprocess.run([str(binary)], check=True, capture_output=True,
                                  text=True, timeout=30).stdout.splitlines()

    def test_a_typed_key_leaves_no_key_code(self):
        # a, 1, space, keypad 1
        self.assertEqual(self.lines([0, 18, 49, 83]), ['keyDown shown=["2"]'] * 4)

    def test_the_control_keys_show_their_code(self):
        # esc, backspace, return, keypad enter
        self.assertEqual(self.lines([53, 51, 36, 76]),
                         [f'keyDown code={code} shown=["2"]' for code in (53, 51, 36, 76)])


if __name__ == "__main__":
    unittest.main()
