"""`grub-theme-kit customize`: make your own version of any theme without touching the original.

Everything happens on a copy. The source theme (or archive) is never modified,
and the result is checked and repaired for GRUB at the end.
"""

import re
import shutil
from pathlib import Path

from . import images
from .check import check_theme, pf2_name, print_report
from .theme import append_component, parse, require_valid, set_global
from .util import KitError, grub_tool, info, magick, ok, parse_resolution, resolve_theme, run

POSITIONS = ("top", "center", "bottom", "top-left", "top-right", "bottom-left", "bottom-right")


def _render(src, dest, width, height, extra=()):
    """Rasterise any input (SVG included, sharply) into a box of width x height."""
    src = Path(src)
    pre = ["-background", "none", "-density", "600"] if src.suffix.lower() == ".svg" else []
    magick(*pre, f"{src}[0]", "-auto-orient", "-resize", f"{width}x{height}", *extra, f"PNG32:{dest}")


def background(src, dest, width, height, darken=0, blur=0):
    ops = ["-auto-orient", "-resize", f"{width}x{height}^", "-gravity", "center", "-extent", f"{width}x{height}"]
    if blur:
        ops += ["-blur", f"0x{blur}"]
    if darken:
        ops += ["-fill", "black", "-colorize", f"{darken}%"]
    magick(f"{src}[0]", *ops, "-strip", "-colorspace", "sRGB", "-type", "TrueColor", "-interlace", "none",
           "-sampling-factor", "2x2", "-quality", "92", f"JPEG:{dest}")


def replace_image(theme_dir, name, src, scale=100):
    """Swap one of the theme's images for src, keeping the original canvas size (centred, padded).

    scale is how much of that canvas the new picture may fill, in percent.
    """
    target = theme_dir / name
    if not target.is_file():
        raise KitError(f"--replace-image: {name} is not a file in the theme")
    old = images.inspect(target)
    if not old.width:
        raise KitError(f"--replace-image: cannot read the size of {name}")
    tmp = target.with_name("." + target.stem + ".new.png")
    fit_w, fit_h = max(1, round(old.width * scale / 100)), max(1, round(old.height * scale / 100))
    _render(src, tmp, fit_w, fit_h, ["-gravity", "center", "-extent", f"{old.width}x{old.height}"])
    tmp.replace(target)
    if target.suffix.lower() != ".png":  # keep the name the theme expects, re-encoded to match it
        images.fix(target)
    info(f"replaced {name} ({old.width}x{old.height}) with {Path(src).name}"
         + (f" at {scale:g}%" if scale != 100 else ""))


def logo_geometry(position, w, h, screen_w, screen_h):
    margin = round(screen_h * 0.06)
    center_left = f"50%-{w // 2}"
    table = {
        "top": (center_left, str(margin)),
        "center": (center_left, f"50%-{h // 2}"),
        "bottom": (center_left, f"100%-{h + margin}"),
        "top-left": (str(margin), str(margin)),
        "top-right": (f"100%-{w + margin}", str(margin)),
        "bottom-left": (str(margin), f"100%-{h + margin}"),
        "bottom-right": (f"100%-{w + margin}", f"100%-{h + margin}"),
    }
    if position in table:
        return table[position]
    if "," in position:  # raw GRUB expressions, e.g. "10%,40%-80"
        left, top = (p.strip() for p in position.split(",", 1))
        return left, top
    raise KitError(f"--logo-position must be one of {', '.join(POSITIONS)} or LEFT,TOP")


def add_font(theme_dir, spec):
    """Convert a TTF/OTF to GRUB's .pf2 at one size and return the name to use in theme.txt."""
    path, _, size = spec.rpartition(":")
    if not path or not size.isdigit():
        raise KitError(f"--add-font expects FILE:SIZE, e.g. Inter-Bold.ttf:24 (got '{spec}')")
    src = Path(path).expanduser()
    if not src.is_file():
        raise KitError(f"--add-font: {src} does not exist")
    dest = theme_dir / f"{re.sub(r'[^A-Za-z0-9_-]+', '-', src.stem)}-{size}.pf2"
    run([grub_tool("mkfont"), "-s", size, "-o", dest, src])
    name = pf2_name(dest)
    info(f"converted {src.name} at {size}px into {dest.name}; use it as \"{name}\" in theme.txt")
    return name


def validate(args):
    """Catch bad arguments before anything is copied."""
    files = [("--background", args.background), ("--logo", args.logo)]
    for spec in args.replace_image or []:
        name, sep, src = spec.partition("=")
        if not sep or not name:
            raise KitError(f"--replace-image expects NAME=IMAGE (got '{spec}')")
        files.append(("--replace-image", src))
    for option, path in files:
        if path and not Path(path).expanduser().is_file():
            raise KitError(f"{option}: {path} does not exist")
    if not 0 <= args.darken <= 100:
        raise KitError("--darken must be between 0 and 100")
    if not 1 <= args.replace_scale <= 100:
        raise KitError("--replace-scale must be between 1 and 100")
    if not 1 <= args.logo_size <= 100:
        raise KitError("--logo-size must be between 1 and 100")
    if args.resolution:
        parse_resolution(args.resolution)


def command(args):
    validate(args)
    source_dir, tmp = resolve_theme(args.theme, args.variant)
    final = Path(args.output).expanduser()
    if final.exists() and not args.force:
        raise KitError(f"{final} already exists (use --force to overwrite it)")
    if final.resolve() == source_dir.resolve() or final.resolve() in source_dir.resolve().parents:
        raise KitError("the output directory cannot be the source theme or one of its parents")
    # Build next to the destination and only swap it in when everything worked.
    out = final.with_name(final.name + ".partial")
    shutil.rmtree(out, ignore_errors=True)
    try:
        shutil.copytree(source_dir, out, symlinks=False)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    info(f"copied {source_dir.name}")
    try:
        _customize(args, out)
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise
    if final.exists():
        shutil.rmtree(final)
    out.rename(final)
    ok(f"customized theme ready in {final}\n   next: grub-theme-kit preview {final}")


def _customize(args, out):
    theme_file = out / "theme.txt"
    text = theme_file.read_text(encoding="utf-8-sig")
    require_valid(parse(text), theme_file)

    if args.resolution:
        screen_w, screen_h = parse_resolution(args.resolution)
    else:
        current = parse(text).get_global("desktop-image")
        bg = images.inspect(out / current) if current and (out / current).is_file() else None
        screen_w, screen_h = (bg.width, bg.height) if bg and bg.width else (1920, 1080)
    info(f"target screen: {screen_w}x{screen_h}")

    if args.background:
        name = "custom-background.jpg"
        background(args.background, out / name, screen_w, screen_h, args.darken, args.blur)
        text = set_global(text, "desktop-image", name)
        info(f"background: {Path(args.background).name} -> {name}"
             + (f", darkened {args.darken}%" if args.darken else "") + (f", blur {args.blur}" if args.blur else ""))

    for spec in args.replace_image or []:
        name, _, src = spec.partition("=")
        replace_image(out, name, src, args.replace_scale)

    if args.logo:
        max_h = round(screen_h * args.logo_size / 100)
        logo = out / "custom-logo.png"
        _render(args.logo, logo, round(screen_w * 0.8), max_h)
        img = images.inspect(logo)
        left, top = logo_geometry(args.logo_position, img.width, img.height, screen_w, screen_h)
        text = append_component(text, "image", {"left": left, "top": top, "width": str(img.width),
                                                "height": str(img.height), "file": "custom-logo.png"},
                                comment="Logo added by grub-theme-kit")
        info(f"logo: {Path(args.logo).name} at {img.width}x{img.height}, {args.logo_position}")

    added_fonts = [add_font(out, spec) for spec in args.add_font or []]

    if args.title is not None:
        text = set_global(text, "title-text", args.title)
        font = args.title_font or (added_fonts[0] if added_fonts else None)
        if font:
            text = set_global(text, "title-font", font)
        if args.title_color:
            text = set_global(text, "title-color", args.title_color)

    for spec in args.set or []:
        key, sep, value = spec.partition("=")
        if not sep or not re.fullmatch(r"[a-z][a-z-]*", key):
            raise KitError(f"--set expects a global property, e.g. --set desktop-color=#202020 (got '{spec}')")
        text = set_global(text, key, value)

    require_valid(parse(text), "the edited theme.txt")
    theme_file.write_text(text, encoding="utf-8")
    print_report(check_theme(out, fix=True), Path(args.output).expanduser())
