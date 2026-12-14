import subprocess
import unittest

from grubthemekit import images
from helpers import TempDirTest, needs_magick


@needs_magick
class InspectTest(TempDirTest):
    def make(self, name, *args):
        path = self.tmp / name
        subprocess.run(["magick", "-size", "64x32", "gradient:white-black", *args], check=True)
        return images.inspect(path)

    def test_good_files(self):
        self.assertEqual(self.make("a.png", f"PNG32:{self.tmp / 'a.png'}").problems, ())
        self.assertEqual(self.make("b.png", f"PNG24:{self.tmp / 'b.png'}").problems, ())
        info = self.make("c.jpg", f"JPEG:{self.tmp / 'c.jpg'}")
        self.assertEqual(info.problems, ())
        self.assertEqual((info.width, info.height), (64, 32))

    def test_grey_alpha_png_is_refused(self):
        # The exact file type behind GRUB's "png: color type not supported".
        info = self.make("ga.png", "-alpha", "on", "-define", "png:color-type=4", f"PNG:{self.tmp / 'ga.png'}")
        self.assertTrue(any("grey+alpha" in p for p in info.problems), info.problems)

    def test_grey_png_is_refused(self):
        # GRUB 2.12 png.c: greyscale without colour has no decoder path.
        info = self.make("g.png", "-define", "png:color-type=0", f"PNG:{self.tmp / 'g.png'}")
        self.assertTrue(any("grey PNG" in p for p in info.problems), info.problems)

    def test_palette_png_is_only_a_warning(self):
        # Palette PNGs load since GRUB 2.12, but not on older releases.
        info = self.make("p.png", f"PNG8:{self.tmp / 'p.png'}")
        self.assertEqual(info.problems, ())
        self.assertTrue(any("2.12" in n for n in info.notes), info.notes)

    def test_jpeg_1x2_luma_sampling_is_accepted(self):
        info = self.make("s.jpg", "-sampling-factor", "1x2", f"JPEG:{self.tmp / 's.jpg'}")
        self.assertEqual(info.problems, ())

    def test_interlaced_png_is_refused(self):
        info = self.make("i.png", "-interlace", "PNG", f"PNG24:{self.tmp / 'i.png'}")
        self.assertTrue(any("interlaced" in p for p in info.problems), info.problems)

    def test_progressive_jpeg_is_refused(self):
        info = self.make("p.jpg", "-interlace", "JPEG", f"JPEG:{self.tmp / 'p.jpg'}")
        self.assertTrue(any("progressive" in p for p in info.problems), info.problems)

    def test_cmyk_jpeg_is_refused(self):
        info = self.make("k.jpg", "-colorspace", "CMYK", f"JPEG:{self.tmp / 'k.jpg'}")
        self.assertTrue(any("CMYK" in p for p in info.problems), info.problems)

    def test_wrong_extension_is_refused(self):
        info = self.make("png.jpg", f"PNG32:{self.tmp / 'png.jpg'}")
        self.assertTrue(any("named *.jpg" in p for p in info.problems), info.problems)

    def test_webp_is_refused(self):
        info = self.make("w.png", f"WEBP:{self.tmp / 'w.png'}")
        self.assertTrue(any("WEBP" in p for p in info.problems), info.problems)

    def test_fix_repairs_everything(self):
        cases = [("ga.png", "PNG", ["-alpha", "on", "-define", "png:color-type=4"]),
                 ("g.png", "PNG", ["-define", "png:color-type=0"]), ("i.png", "PNG24", ["-interlace", "PNG"]),
                 ("p.jpg", "JPEG", ["-interlace", "JPEG"]), ("k.jpg", "JPEG", ["-colorspace", "CMYK"]),
                 ("png.jpg", "PNG32", [])]
        for name, fmt, args in cases:
            bad = self.make(name, *args, f"{fmt}:{self.tmp / name}")
            self.assertTrue(bad.problems, name)
            fixed = images.fix(self.tmp / name)
            self.assertEqual((fixed.problems, fixed.notes), ((), ()), name)


if __name__ == "__main__":
    unittest.main()
