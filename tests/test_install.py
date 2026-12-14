"""install/uninstall against a fake root, with stand-ins for grub-mkconfig and grub-script-check."""

import io
import os
import stat
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from grubthemekit import install
from grubthemekit.util import KitError
from helpers import TempDirTest, needs_magick

FEDORA_DEFAULT_GRUB = """GRUB_TIMEOUT=5
GRUB_DEFAULT=saved
GRUB_TERMINAL_OUTPUT="console"
GRUB_CMDLINE_LINUX="rhgb quiet"
GRUB_ENABLE_BLSCFG=true
"""

# Mimics 00_header: emits "set theme=" only when GRUB_THEME is set and the file exists.
FAKE_MKCONFIG = """#!/bin/sh
[ "$1" = "-o" ] || exit 2
. "$GRUB_THEME_KIT_ROOT/etc/default/grub"
[ -n "$FAIL_MKCONFIG" ] && { echo "boom" >&2; exit 1; }
{
  echo "### generated"
  if [ -n "$GRUB_THEME" ] && [ -f "$GRUB_THEME_KIT_ROOT$GRUB_THEME" ]; then echo "set theme=$GRUB_THEME"; fi
} > "$2"
"""


def tool(directory, name, body):
    path = directory / name
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@needs_magick
class InstallTest(TempDirTest):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "root"
        (self.root / "etc/default").mkdir(parents=True)
        (self.root / "boot/grub2").mkdir(parents=True)
        (self.root / "boot/grub2/grub.cfg").write_text("### old config\n")
        self.default_grub = self.root / "etc/default/grub"
        self.default_grub.write_text(FEDORA_DEFAULT_GRUB)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        tool(bin_dir, "grub2-mkconfig", FAKE_MKCONFIG)
        tool(bin_dir, "grub2-script-check", "#!/bin/sh\nexit 0\n")
        env = {"GRUB_THEME_KIT_ROOT": str(self.root), "PATH": f"{bin_dir}:{os.environ['PATH']}"}
        patches = [mock.patch.dict(os.environ, env), mock.patch.object(install, "ROOT", self.root),
                   mock.patch("sys.stderr", io.StringIO()), mock.patch("sys.stdout", io.StringIO())]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.theme = self.make_theme("my-theme")

    def args(self, **kw):
        base = dict(theme=str(self.theme), name=None, resolution="1920x1080", dry_run=False, variant=None)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_install_configures_and_regenerates(self):
        install.install(self.args())
        text = self.default_grub.read_text()
        self.assertIn('GRUB_THEME="/boot/grub2/themes/my-theme/theme.txt"', text)
        self.assertIn('GRUB_TERMINAL_OUTPUT="gfxterm"', text)  # "console" would hide every theme
        self.assertIn('GRUB_GFXMODE="1920x1080,auto"', text)
        self.assertTrue((self.root / "boot/grub2/themes/my-theme/theme.txt").is_file())
        cfg = (self.root / "boot/grub2/grub.cfg").read_text()
        self.assertIn("set theme=/boot/grub2/themes/my-theme/theme.txt", cfg)
        self.assertEqual((self.root / "boot/grub2/grub.cfg.grub-theme-kit.bak").read_text(), "### old config\n")
        self.assertTrue(list((self.root / "etc/default").glob("grub.grub-theme-kit-*.bak")))

    def test_failed_regeneration_rolls_back(self):
        with mock.patch.dict(os.environ, {"FAIL_MKCONFIG": "1"}), self.assertRaises(KitError):
            install.install(self.args())
        self.assertEqual(self.default_grub.read_text(), FEDORA_DEFAULT_GRUB)
        self.assertEqual((self.root / "boot/grub2/grub.cfg").read_text(), "### old config\n")
        self.assertEqual(list((self.root / "boot/grub2").glob("grub.cfg.new-*")), [])

    def test_dry_run_changes_nothing(self):
        install.install(self.args(dry_run=True))
        self.assertEqual(self.default_grub.read_text(), FEDORA_DEFAULT_GRUB)
        self.assertFalse((self.root / "boot/grub2/themes").exists())

    def test_broken_theme_is_not_installed(self):
        (self.theme / "background.png").unlink()
        with self.assertRaises(KitError):
            install.install(self.args())
        self.assertEqual(self.default_grub.read_text(), FEDORA_DEFAULT_GRUB)

    def test_debian_layout(self):
        (self.root / "boot/grub2/grub.cfg").unlink()
        (self.root / "boot/grub2").rmdir()
        (self.root / "boot/grub").mkdir()
        bin_dir = Path(os.environ["PATH"].split(":")[0])
        for name in ("mkconfig", "script-check"):
            (bin_dir / f"grub2-{name}").rename(bin_dir / f"grub-{name}")
        install.install(self.args())
        self.assertIn("set theme=/boot/grub/themes/my-theme/theme.txt",
                      (self.root / "boot/grub/grub.cfg").read_text())

    def test_uninstall(self):
        install.install(self.args())
        install.uninstall(SimpleNamespace(name="my-theme", dry_run=False))
        text = self.default_grub.read_text()
        self.assertRegex(text, r'(?m)^#GRUB_THEME=')
        self.assertNotIn("set theme=", (self.root / "boot/grub2/grub.cfg").read_text())
        self.assertFalse((self.root / "boot/grub2/themes/my-theme").exists())


class DefaultGrubTest(unittest.TestCase):
    def test_grub_terminal_console_is_disabled(self):
        text = install.plan_default_grub('GRUB_TERMINAL="console"\n', "/boot/grub/themes/t/theme.txt", None)
        self.assertRegex(text, r'(?m)^#GRUB_TERMINAL="console"')
        self.assertIn('GRUB_THEME="/boot/grub/themes/t/theme.txt"', text)

    def test_new_value_goes_under_commented_example(self):
        text = install.set_var("A=1\n#GRUB_GFXMODE=640x480\nB=2\n", "GRUB_GFXMODE", "1920x1080,auto")
        self.assertEqual(text, 'A=1\n#GRUB_GFXMODE=640x480\nGRUB_GFXMODE="1920x1080,auto"\nB=2\n')

    def test_last_assignment_wins(self):
        self.assertEqual(install.get_var("X=1\nX=2\n", "X"), "2")


if __name__ == "__main__":
    unittest.main()
