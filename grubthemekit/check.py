"""`grub-theme-kit check`: find what would make GRUB ignore or mangle a theme, before rebooting."""

import struct
from pathlib import Path

from . import images
from .theme import PIXMAP_PARTS, parse, referenced_fonts, referenced_images
from .util import KitError, error, info, ok, warn

# Loaded by grub-mkconfig's 00_header through GRUB_FONT on every distro.
FALLBACK_FONTS = {"Unifont Regular 16"}


def pf2_name(path):
    """The name GRUB knows a .pf2 font by, read from its NAME section."""
    data = Path(path).read_bytes()[:4096]
    pos = 0
    while pos + 8 <= len(data):
        tag = data[pos:pos + 4]
        (length,) = struct.unpack(">I", data[pos + 4:pos + 8])
        if tag == b"NAME":
            return data[pos + 8:pos + 8 + length].split(b"\0")[0].decode("utf-8", "replace")
        if tag == b"CHIX":
            break
        pos += 8 + length
    return None


def theme_fonts(theme_dir):
    """Fonts grub-mkconfig loads (*.pf2 at the top of the theme and in f/) and the ones it misses."""
    loaded, ignored = {}, {}
    for pf2 in sorted(theme_dir.rglob("*.pf2")):
        rel = pf2.relative_to(theme_dir)
        target = loaded if len(rel.parts) == 1 or rel.parts[:-1] == ("f",) else ignored
        name = pf2_name(pf2)
        if name:
            target[name] = rel
    return loaded, ignored


class Report:
    def __init__(self):
        self.errors, self.warnings, self.notes = [], [], []

    def error(self, msg):
        self.errors.append(msg)

    def warning(self, msg):
        self.warnings.append(msg)

    def note(self, msg):
        self.notes.append(msg)


def check_theme(theme_dir, fix=False):
    theme_dir = Path(theme_dir)
    report = Report()
    theme_file = theme_dir / "theme.txt"
    raw = theme_file.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        report.error("theme.txt is not UTF-8")
        text = raw.decode("latin-1")
    if b"\r\n" in raw:
        report.warning("theme.txt has Windows (CRLF) line endings; convert with: sed -i 's/\\r$//' theme.txt")
    if raw.startswith(b"\xef\xbb\xbf"):
        report.error("theme.txt starts with a UTF-8 BOM, which GRUB reads as part of the first property")

    theme = parse(text.lstrip("﻿"))
    for e in theme.errors:
        report.error(f"theme.txt {e}")

    # 1. Every file the theme names must exist (relative to the theme directory).
    for prop in referenced_images(theme):
        value = prop.value
        where = f"theme.txt line {prop.line} ({prop.name})"
        if value.startswith(("/", "(")):
            report.note(f"{where}: absolute GRUB path '{value}' cannot be checked from here")
            continue
        if "*" in value:
            found = [p for p in PIXMAP_PARTS if (theme_dir / value.replace("*", p)).is_file()]
            if not found:
                report.warning(f"{where}: no file matches '{value}' (expected e.g. "
                               f"{value.replace('*', 'c')}); that part is drawn empty")
            continue
        if not (theme_dir / value).is_file():
            report.error(f"{where}: '{value}' does not exist; GRUB drops the whole theme and "
                         "stops at boot with 'Press any key to continue...'")

    # 2. Every image must be in a form GRUB's decoders accept.
    checked = 0
    for path in sorted(theme_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in images.EXTENSIONS:
            continue
        checked += 1
        img = images.inspect(path)
        rel = path.relative_to(theme_dir)
        if (img.problems or img.notes) and fix:
            fixed = images.fix(path)
            if fixed.problems:
                report.error(f"{rel}: could not fix: {'; '.join(fixed.problems)}")
            else:
                report.note(f"{rel}: fixed ({'; '.join(img.problems + img.notes)})")
            continue
        for p in img.problems:
            report.error(f"{rel}: {p}")
        for n in img.notes:
            report.warning(f"{rel}: {n}")
    for path in sorted(theme_dir.rglob("*")):
        if path.suffix.lower() in (".webp", ".svg", ".gif", ".bmp") and path.is_file():
            report.note(f"{path.relative_to(theme_dir)}: GRUB cannot read {path.suffix} files; "
                        "fine if nothing uses it")

    # grub-mkconfig's 00_header only writes "insmod png/jpeg/tga" when a file of that type sits
    # next to theme.txt. Distro-signed GRUB images usually have them built in, others do not.
    top_level = {p.suffix.lower() for p in theme_dir.iterdir() if p.is_file()}
    used = {p.suffix.lower() for p in theme_dir.rglob("*") if p.is_file()} & set(images.EXTENSIONS)
    for module, exts in (("png", {".png"}), ("jpeg", {".jpg", ".jpeg"}), ("tga", {".tga"})):
        if used & exts and not top_level & exts:
            report.note(f"{module} images only in subfolders: grub-mkconfig will not 'insmod {module}' for them; "
                        "fine on most distros, where it is built into GRUB")

    # 3. The background should match the screen, or GRUB stretches it.
    desktop = theme.get_global("desktop-image")
    if desktop and (theme_dir / desktop).is_file():
        img = images.inspect(theme_dir / desktop)
        if img.width:
            report.note(f"background {desktop} is {img.width}x{img.height}; GRUB stretches it to the screen, "
                        "so photos look best at your exact resolution (GRUB_GFXMODE)")
    elif not desktop and not theme.get_global("desktop-color"):
        report.note("no desktop-image nor desktop-color: GRUB paints the background black")

    # 4. Fonts: GRUB only reads .pf2, only loads the ones in the theme root or f/,
    #    and silently swaps a font it cannot find for its built-in one.
    loaded, ignored = theme_fonts(theme_dir)
    for name, rel in ignored.items():
        if name not in loaded:
            report.warning(f"{rel} ({name}) is in a subfolder grub-mkconfig never loads; "
                           "move it next to theme.txt")
    available = set(loaded) | FALLBACK_FONTS
    for prop in referenced_fonts(theme):
        if prop.value not in available:
            known = ", ".join(sorted(loaded)) or "none"
            report.warning(f"theme.txt line {prop.line}: font '{prop.value}' is not in the theme "
                           f"(theme fonts: {known}); GRUB falls back to its default font")
    for path in sorted(theme_dir.rglob("*")):
        if path.suffix.lower() in (".ttf", ".otf") and path.is_file():
            report.note(f"{path.relative_to(theme_dir)}: GRUB needs .pf2 fonts. Convert with "
                        f"grub-theme-kit customize --add-font {path.name}:SIZE (or grub2-mkfont)")

    # 5. Menu icons are looked up as icons/<class>.png for each --class of an entry.
    if any(c == "boot_menu" for c, _ in theme.components) and not (theme_dir / "icons").is_dir():
        report.note("no icons/ folder: menu entries are shown without icons")

    size = sum(p.stat().st_size for p in theme_dir.rglob("*") if p.is_file())
    if size > 25 * 1024 * 1024:
        report.warning(f"the theme is {size // (1024 * 1024)} MiB; GRUB reads it from disk at every "
                       "boot, which can add seconds")
    report.note(f"{checked} images, {len(loaded)} fonts, {len(theme.components)} components checked")
    return report


def print_report(report, theme_dir):
    for n in report.notes:
        info(n)
    for w in report.warnings:
        warn(w)
    for e in report.errors:
        error(e)
    if report.errors:
        raise KitError(f"{len(report.errors)} error(s) in {theme_dir}. "
                       "Image errors can be repaired with: grub-theme-kit check --fix")
    ok(f"{theme_dir} looks good to GRUB ({len(report.warnings)} warning(s))")


def command(args):
    from .util import resolve_theme
    theme_dir, tmp = resolve_theme(args.theme, args.variant)
    if tmp and args.fix:
        raise KitError("--fix changes files in place; extract the archive first or use customize")
    label = f"{args.theme} ({theme_dir.name})" if tmp else theme_dir
    try:
        print_report(check_theme(theme_dir, fix=args.fix), label)
    finally:
        if tmp:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
