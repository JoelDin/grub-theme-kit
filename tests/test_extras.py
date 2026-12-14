import os
import subprocess
import unittest
from pathlib import Path

from helpers import TempDirTest

SCRIPT = Path(__file__).resolve().parent.parent / "extras" / "10_linux_windows"


class ReorderTest(TempDirTest):
    def test_windows_goes_between_linux_and_advanced_options(self):
        (self.tmp / "10_linux").write_text(
            "echo '### header'\n"
            "echo \"menuentry 'Fedora Linux' {\"\necho '}'\n"
            "echo \"submenu 'Advanced options for Fedora Linux' {\"\n"
            "echo \"  menuentry 'Fedora Linux (rescue)' {\"\necho '  }'\necho '}'\n")
        (self.tmp / "30_os-prober").write_text(
            "[ \"$GRUB_DISABLE_OS_PROBER\" = false ] || exit 0\n"
            "echo \"menuentry 'Windows Boot Manager' {\"\necho '}'\n")
        out = subprocess.run(["sh", str(SCRIPT)], env={**os.environ, "GRUB_D": str(self.tmp)},
                             capture_output=True, text=True, check=True).stdout
        titles = [line.split("'")[1] for line in out.splitlines() if line.lstrip().startswith(("menuentry", "submenu"))]
        self.assertEqual(titles, ["Fedora Linux", "Windows Boot Manager",
                                  "Advanced options for Fedora Linux", "Fedora Linux (rescue)"])
        self.assertTrue(out.startswith("### header"))


if __name__ == "__main__":
    unittest.main()
