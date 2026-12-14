"""What GRUB's image loaders accept, and how to convert anything else.

GRUB has three tiny decoders of its own (grub-core/video/readers/*.c), far
stricter than any image viewer. A file that opens everywhere else can still
make GRUB print "png: color type not supported" and show no theme at all:

  PNG   RGB or RGBA, 8 or 16 bit, not interlaced (Adam7). Palette images
        load since GRUB 2.12 only. Greyscale, with or without alpha, never.
  JPEG  baseline only (no progressive), 8-bit, 1 or 3 components (no CMYK),
        chroma not subsampled more than 2x2.
  TGA   uncompressed or RLE, true colour.

(Checked against grub-core/video/readers/{png,jpeg}.c of GRUB 2.12.)

GRUB also picks the decoder from the file extension (case-insensitively), so
a PNG saved as "background.jpg" fails too. Everything here reads headers with the standard
library, so checking needs no extra tools; fixing uses ImageMagick.
"""

import struct
from dataclasses import dataclass
from pathlib import Path

from .util import magick

EXTENSIONS = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".tga": "tga"}
_PNG_COLOR_TYPES = {0: "grey", 2: "RGB", 3: "palette", 4: "grey+alpha", 6: "RGBA"}


@dataclass
class ImageInfo:
    path: Path
    format: str  # png, jpeg, tga, other
    width: int = 0
    height: int = 0
    problems: tuple = ()  # reasons GRUB would refuse the file
    notes: tuple = ()  # loads on current GRUB, but worth knowing


def sniff(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8"):
        return "jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data.startswith(b"BM"):
        return "bmp"
    if b"<svg" in data[:1024]:
        return "svg"
    return "other"


def _png(info, data):
    if len(data) < 33 or data[12:16] != b"IHDR":
        return ("truncated PNG header",), ()
    info.width, info.height, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", data[16:29])
    problems, notes = [], []
    name = _PNG_COLOR_TYPES.get(ctype, f"type {ctype}")
    if ctype in (0, 4):
        problems.append(f"{name} PNG (GRUB: 'png: color type not supported')")
    elif ctype == 3:
        if depth not in (4, 8):
            problems.append(f"{depth}-bit palette PNG (GRUB: 'png: bit depth must be 8 or 16')")
        else:
            notes.append("palette PNG: GRUB 2.12+ only; older GRUB (Debian 12, Ubuntu 22.04...) refuses it")
    elif ctype not in (2, 6):
        problems.append(f"PNG colour type {ctype} (GRUB: 'png: color type not supported')")
    elif depth not in (8, 16):
        problems.append(f"PNG bit depth {depth} (GRUB: 'png: bit depth must be 8 or 16')")
    if interlace:
        problems.append("interlaced PNG (GRUB: 'png: interlace method not supported')")
    return tuple(problems), tuple(notes)


def _jpeg(info, data):
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return ("corrupt JPEG marker stream",), ()
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        (length,) = struct.unpack(">H", data[i + 2:i + 4])
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            info.height, info.width = struct.unpack(">HH", data[i + 5:i + 9])
            components = data[i + 9]
            problems = []
            if marker == 0xC2:
                problems.append("progressive JPEG (GRUB only decodes baseline JPEG)")
            elif marker != 0xC0:
                problems.append(f"JPEG type SOF{marker - 0xC0} (GRUB only decodes baseline JPEG)")
            if components not in (1, 3):
                problems.append(f"JPEG with {components} colour components (CMYK?), GRUB needs RGB/YCbCr")
            if data[i + 4] != 8:
                problems.append(f"{data[i + 4]}-bit JPEG (GRUB needs 8-bit precision)")
            sampling = [data[i + 11 + 3 * c] for c in range(components) if i + 11 + 3 * c < len(data)]
            luma_ok = sampling and sampling[0] >> 4 in (1, 2) and sampling[0] & 0xF in (1, 2)
            if sampling and (not luma_ok or any(s != 0x11 for s in sampling[1:])):
                problems.append("JPEG subsampling GRUB does not decode (GRUB: 'jpeg: sampling method not "
                                "supported'; use 4:4:4, 4:2:2 or 4:2:0)")
            return tuple(problems), ()
        i += 2 + length
    return ("no image frame found in JPEG",), ()


def inspect(path):
    path = Path(path)
    data = path.read_bytes()[:256 * 1024]
    fmt = sniff(data)
    info = ImageInfo(path, fmt)
    expected = EXTENSIONS.get(path.suffix.lower())
    problems, notes = [], []
    if fmt == "png":
        p, n = _png(info, data)
    elif fmt == "jpeg":
        p, n = _jpeg(info, data)
    elif path.suffix.lower() == ".tga":
        fmt = info.format = "tga"
        p, n = (), ()
        if len(data) >= 18:
            info.width, info.height = struct.unpack("<HH", data[12:16])
            if data[2] not in (2, 10):
                p = (f"TGA image type {data[2]} (GRUB needs true colour, raw or RLE)",)
    else:
        p, n = (f"{fmt.upper()} is not an image format GRUB can read",), ()
    problems += p
    notes += n
    if expected and fmt in EXTENSIONS.values() and fmt != expected:
        problems.append(f"the file is {fmt.upper()} but named *{path.suffix} "
                        "(GRUB picks the decoder from the extension)")
    info.problems, info.notes = tuple(problems), tuple(notes)
    return info


def fix(path):
    """Re-encode in place so that GRUB can read it, keeping the file name."""
    path = Path(path)
    target = EXTENSIONS.get(path.suffix.lower(), "png")
    tmp = path.with_name(path.name + ".tmp")
    src = f"{path}[0]"  # first frame only (GIF/WebP/ICO)
    if target == "png":
        # PNG32 forces 8-bit RGBA: no palette, no grey+alpha. -strip drops colour profiles.
        magick(src, "-strip", "-interlace", "none", "-depth", "8", f"PNG32:{tmp}")
    elif target == "jpeg":
        magick(src, "-strip", "-colorspace", "sRGB", "-type", "TrueColor", "-interlace", "none",
               "-sampling-factor", "2x2", "-quality", "92", f"JPEG:{tmp}")
    else:
        magick(src, "-strip", "-type", "TrueColor", f"TGA:{tmp}")
    tmp.replace(path)
    return inspect(path)
