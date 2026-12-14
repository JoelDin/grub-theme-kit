"""Small helpers shared by every command: logging, external tools, input themes."""

import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

_COLOR = sys.stderr.isatty() and os.environ.get("NO_COLOR") is None


def _paint(code, text):
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


def info(msg):
    print(f"{_paint('1;34', '::')} {msg}", file=sys.stderr)


def ok(msg):
    print(f"{_paint('1;32', 'ok')} {msg}", file=sys.stderr)


def warn(msg):
    print(f"{_paint('1;33', 'warning:')} {msg}", file=sys.stderr)


def error(msg):
    print(f"{_paint('1;31', 'error:')} {msg}", file=sys.stderr)


class KitError(Exception):
    """An error that is reported to the user without a traceback."""


# Package names that provide each tool, used in "not found" hints.
_PACKAGES = {
    "magick": "ImageMagick (Fedora: ImageMagick, Debian/Ubuntu/Arch: imagemagick)",
    "inkscape": "inkscape",
    "qemu-system-x86_64": "QEMU (Fedora: qemu-system-x86, Debian/Ubuntu: qemu-system-x86, Arch: qemu-full)",
    "mkstandalone": "GRUB EFI tools (Fedora: grub2-tools-extra + grub2-efi-x64-modules, "
    "Debian/Ubuntu: grub-efi-amd64-bin, Arch: grub)",
    "mkconfig": "GRUB (grub2-tools / grub-common)",
    "mkfont": "GRUB font tool (Fedora: grub2-tools-extra, Debian/Ubuntu: grub-common)",
    "script-check": "GRUB (grub2-tools / grub-common)",
}


def which(name):
    return shutil.which(name)


def grub_tool(base, prefer="grub2"):
    """GRUB tools are called grub2-* on Fedora/openSUSE and grub-* elsewhere."""
    order = ("grub2", "grub") if prefer == "grub2" else ("grub", "grub2")
    for candidate in (f"{prefix}-{base}" for prefix in order):
        path = which(candidate)
        if path:
            return path
    raise KitError(f"grub-{base} not found. Install {_PACKAGES.get(base, 'GRUB')}.")


def need(tool):
    path = which(tool)
    if not path:
        raise KitError(f"'{tool}' not found. Install {_PACKAGES.get(tool, tool)}.")
    return path


def run(cmd, **kwargs):
    """Run a command, raising KitError with its stderr if it fails."""
    kwargs.setdefault("check", False)
    kwargs.setdefault("text", True)
    kwargs.setdefault("capture_output", True)
    proc = subprocess.run([str(c) for c in cmd], **kwargs)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise KitError(f"{Path(str(cmd[0])).name} failed: {detail}")
    return proc


def magick_cmd():
    """ImageMagick 7 is `magick`; Debian and Ubuntu still ship 6, where the same tool is `convert`."""
    path = which("magick") or which("convert")
    if not path:
        raise KitError(f"ImageMagick not found. Install {_PACKAGES['magick']}.")
    return path


def magick(*args):
    return run([magick_cmd(), *args])


def parse_resolution(text):
    try:
        w, h = text.lower().split("x")
        w, h = int(w), int(h)
    except ValueError:
        raise KitError(f"bad resolution '{text}', expected WIDTHxHEIGHT such as 1920x1080") from None
    if w < 320 or h < 200:
        raise KitError(f"resolution {text} is too small")
    return w, h


# --- Finding the theme inside whatever the user downloaded -----------------

ARCHIVE_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar.zst", ".zip")


def _is_archive(path):
    return path.is_file() and path.name.lower().endswith(ARCHIVE_SUFFIXES)


def _safe_extract(archive, dest):
    """Extract without letting entries escape dest (no absolute paths, no ../, no links out)."""
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            root = dest.resolve()
            for member in zf.namelist():
                target = (dest / member).resolve()
                if root != target and root not in target.parents:
                    raise KitError(f"refusing unsafe path in archive: {member}")
            zf.extractall(dest)
        return
    if name.endswith(".tar.zst"):
        need("zstd")
        tar_path = dest / "archive.tar"
        run(["zstd", "-d", "-q", "-o", tar_path, archive])
        archive = tar_path
    with tarfile.open(archive) as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(dest, filter="data")
        else:  # Python < 3.12 without the backported filter
            root = dest.resolve()
            for member in tf.getmembers():
                target = (dest / member.name).resolve()
                if (root != target and root not in target.parents) or member.issym() or member.islnk():
                    raise KitError(f"refusing unsafe entry in archive: {member.name}")
            tf.extractall(dest)


def find_themes(root):
    """Every directory below root that holds a theme.txt, sorted for stable output."""
    return sorted({p.parent for p in Path(root).rglob("theme.txt") if p.is_file()})


def resolve_theme(source, variant=None):
    """Turn a theme directory, a theme.txt or an archive into one theme directory.

    Returns (theme_dir, tempdir_or_None). The caller removes the temp dir.
    """
    source = Path(source).expanduser()
    if not source.exists():
        raise KitError(f"{source} does not exist")
    tmp = None
    if source.is_file() and source.name == "theme.txt":
        root = source.parent
    elif _is_archive(source):
        tmp = tempfile.mkdtemp(prefix="grub-theme-kit-")
        _safe_extract(source, Path(tmp))
        root = Path(tmp)
    elif source.is_dir():
        root = source
    else:
        raise KitError(f"{source} is not a theme directory, a theme.txt or a supported archive "
                       f"({', '.join(ARCHIVE_SUFFIXES)})")

    themes = find_themes(root)
    if not themes:
        raise KitError(f"no theme.txt found in {source}")
    if variant:
        matches = [t for t in themes if t.name == variant] or [t for t in themes if variant in str(t.relative_to(root))]
        if len(matches) != 1:
            listed = "\n  ".join(str(t.relative_to(root)) for t in themes)
            raise KitError(f"--variant '{variant}' matches {len(matches)} themes. Available:\n  {listed}")
        return matches[0], tmp
    if len(themes) > 1:
        listed = "\n  ".join(str(t.relative_to(root)) for t in themes)
        raise KitError(f"{source} contains {len(themes)} themes, pick one with --variant "
                       f"(its folder name or a unique part of its path):\n  {listed}")
    return themes[0], tmp
