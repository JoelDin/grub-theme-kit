import io
import subprocess
import tarfile
import zipfile
from contextlib import redirect_stderr

from grubthemekit.check import check_theme
from grubthemekit.cli import main
from grubthemekit.theme import parse
from grubthemekit.util import KitError, resolve_theme
from helpers import TempDirTest, needs_magick


def run_cli(*argv):
    err = io.StringIO()
    with redirect_stderr(err):
        code = main([str(a) for a in argv])
    return code, err.getvalue()


@needs_magick
class CustomizeTest(TempDirTest):
    def setUp(self):
        super().setUp()
        self.theme = self.make_theme()
        self.photo = self.tmp / "photo.webp"  # a format GRUB cannot read: customize must convert it
        subprocess.run(["magick", "-size", "3000x2000", "gradient:orange-purple", str(self.photo)], check=True)
        self.logo = self.tmp / "logo.svg"
        self.logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50">'
                             '<rect width="100" height="50" fill="red"/></svg>')

    def test_full_customization(self):
        out = self.tmp / "out"
        code, log = run_cli("customize", self.theme, "-o", out, "--resolution", "1280x720",
                            "--background", self.photo, "--darken", "30", "--logo", self.logo,
                            "--logo-position", "top-right", "--title", "Hello", "--set", "desktop-color=#000000")
        self.assertEqual(code, 0, log)
        theme = parse((out / "theme.txt").read_text())
        self.assertEqual(theme.errors, [])
        self.assertEqual(theme.get_global("desktop-image"), "custom-background.jpg")
        self.assertEqual(theme.get_global("title-text"), "Hello")
        self.assertEqual(theme.get_global("desktop-color"), "#000000")
        self.assertIn("custom-logo.png", {p.value for p in theme.props if p.name == "file"})
        self.assertEqual(check_theme(out).errors, [])
        size = subprocess.run(["magick", "identify", "-format", "%wx%h", str(out / "custom-background.jpg")],
                              capture_output=True, text=True).stdout
        self.assertEqual(size, "1280x720")
        self.assertTrue((self.theme / "background.png").is_file())  # source untouched
        self.assertNotIn("Hello", (self.theme / "theme.txt").read_text())

    def test_replace_image_keeps_canvas(self):
        out = self.tmp / "out"
        code, log = run_cli("customize", self.theme, "-o", out, "--replace-image", f"select_c.png={self.logo}")
        self.assertEqual(code, 0, log)
        size = subprocess.run(["magick", "identify", "-format", "%wx%h", str(out / "select_c.png")],
                              capture_output=True, text=True).stdout
        self.assertEqual(size, "8x8")

    def test_refuses_to_overwrite(self):
        out = self.tmp / "out"
        out.mkdir()
        code, log = run_cli("customize", self.theme, "-o", out)
        self.assertEqual(code, 1)
        self.assertIn("already exists", log)

    def test_check_fix_repairs_bad_images(self):
        subprocess.run(["magick", "-size", "640x480", "xc:gray", "-alpha", "on", "-define", "png:color-type=4",
                        f"PNG:{self.theme / 'background.png'}"], check=True)
        code, log = run_cli("check", self.theme)
        self.assertEqual(code, 1)
        self.assertIn("grey+alpha", log)
        code, log = run_cli("check", self.theme, "--fix")
        self.assertEqual(code, 0, log)


@needs_magick
class ArchiveTest(TempDirTest):
    def test_tarball_with_variants(self):
        for name in ("pack/dark", "pack/light"):
            self.make_theme(name)
        archive = self.tmp / "pack.tar.gz"
        with tarfile.open(archive, "w:gz") as tf:
            tf.add(self.tmp / "pack", arcname="pack")
        with self.assertRaisesRegex(KitError, "contains 2 themes"):
            resolve_theme(archive)
        theme, tmp = resolve_theme(archive, "light")
        self.assertEqual(theme.name, "light")
        self.assertTrue((theme / "theme.txt").is_file())

    def test_zip_slip_is_refused(self):
        archive = self.tmp / "evil.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("../../escaped/theme.txt", "title-text: \"\"\n")
        with self.assertRaisesRegex(KitError, "unsafe"):
            resolve_theme(archive)


class PreviewConfigTest(TempDirTest):
    @needs_magick
    def test_generated_grub_cfg_is_valid(self):
        import shutil

        from grubthemekit.preview import DEFAULT_ENTRIES, grub_cfg
        cfg = grub_cfg(self.make_theme(), 1920, 1080, 30, DEFAULT_ENTRIES)
        self.assertIn("set theme=$prefix/themes/preview/theme.txt", cfg)
        self.assertIn('submenu "Advanced options for Fedora Linux"', cfg)
        checker = shutil.which("grub2-script-check") or shutil.which("grub-script-check")
        if checker:
            path = self.tmp / "grub.cfg"
            path.write_text(cfg)
            subprocess.run([checker, str(path)], check=True)
