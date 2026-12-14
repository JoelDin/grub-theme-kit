import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

# Tests call ImageMagick 7's `magick` directly; the tool itself also accepts 6's `convert`.
HAS_MAGICK = shutil.which("magick") is not None
needs_magick = unittest.skipUnless(HAS_MAGICK, "ImageMagick 7 (magick) not installed")

THEME_TXT = """# test theme
title-text: ""
desktop-image: "background.png"
desktop-color: "#101010"

+ boot_menu {
  left = 30%
  top = 30%
  width = 40%
  height = 40%
  item_font = "Unifont Regular 16"
  item_color = #cccccc
  selected_item_pixmap_style = "select_*.png"
}

+ label {
  top = 80%
  left = 0
  width = 100%
  align = "center"
  id = "__timeout__"
  text = "Booting in %d seconds"
}
"""


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def make_theme(self, name="theme", text=THEME_TXT):
        theme = self.tmp / name
        theme.mkdir(parents=True)
        (theme / "theme.txt").write_text(text)
        if HAS_MAGICK:
            subprocess.run(["magick", "-size", "640x480", "xc:#203040", f"PNG24:{theme / 'background.png'}"],
                           check=True)
            subprocess.run(["magick", "-size", "8x8", "xc:#ffffff", f"PNG32:{theme / 'select_c.png'}"], check=True)
        return theme
