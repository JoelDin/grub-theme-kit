"""Command line entry point."""

import argparse

from . import __version__
from .util import KitError, error

EPILOG = """examples:
  grub-theme-kit check ~/Downloads/some-theme.tar.gz
  grub-theme-kit customize some-theme.tar.gz -o my-theme --background photo.jpg --darken 30 --logo logo.svg
  grub-theme-kit preview my-theme --screenshot my-theme.png
  sudo grub-theme-kit install my-theme --resolution 1920x1080
"""


def build_parser():
    parser = argparse.ArgumentParser(
        prog="grub-theme-kit",
        description="Check, customize, preview and safely install any GRUB theme.",
        epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def theme_args(p):
        p.add_argument("theme", help="theme directory, its theme.txt, or a downloaded archive (.tar.gz, .zip...)")
        p.add_argument("--variant", help="which theme to use when the source holds several (folder name)")

    p = sub.add_parser("check", help="find problems that would make GRUB ignore the theme")
    theme_args(p)
    p.add_argument("--fix", action="store_true", help="re-encode images GRUB cannot read (edits the theme in place)")

    p = sub.add_parser("customize", help="make a copy of a theme with your background, logo, title and fonts")
    theme_args(p)
    p.add_argument("-o", "--output", required=True, help="directory to create for the new theme")
    p.add_argument("--force", action="store_true", help="overwrite the output directory if it exists")
    p.add_argument("--resolution", help="screen size WxH (default: size of the theme's background, or 1920x1080)")
    g = p.add_argument_group("background")
    g.add_argument("--background", metavar="IMAGE", help="any image (JPEG, PNG, WebP...), cropped to fill the screen")
    g.add_argument("--darken", type=int, default=0, metavar="PERCENT", help="darken it so the menu stays readable")
    g.add_argument("--blur", type=float, default=0, metavar="SIGMA", help="blur it, e.g. 8")
    g = p.add_argument_group("images")
    g.add_argument("--logo", metavar="IMAGE", help="add a logo (SVG or bitmap) on top of the theme")
    g.add_argument("--logo-size", type=float, default=18, metavar="PERCENT",
                   help="logo height as a percentage of the screen height (default 18)")
    g.add_argument("--logo-position", default="top", metavar="POS",
                   help="top, center, bottom, top-left, top-right, bottom-left, bottom-right, or LEFT,TOP "
                        "in GRUB units such as '10%%,40%%-80' (default top)")
    g.add_argument("--replace-image", action="append", metavar="FILE=IMAGE",
                   help="swap an image of the theme, keeping its size (repeatable), e.g. logo.png=mine.svg")
    g.add_argument("--replace-scale", type=float, default=100, metavar="PERCENT",
                   help="how much of the replaced image's canvas the new one may fill (default 100)")
    g = p.add_argument_group("text and fonts")
    g.add_argument("--title", metavar="TEXT", help="text shown above the menu (title-text)")
    g.add_argument("--title-color", metavar="COLOR", help="e.g. '#ffffff'")
    g.add_argument("--title-font", metavar="NAME", help="font name for the title, e.g. 'Inter Bold 24'")
    g.add_argument("--add-font", action="append", metavar="TTF:SIZE",
                   help="convert a TTF/OTF font to GRUB's .pf2 at SIZE (repeatable)")
    g.add_argument("--set", action="append", metavar="KEY=VALUE",
                   help="set any global theme.txt property, e.g. desktop-color=#1e1e2e (repeatable)")

    p = sub.add_parser("preview", help="boot the theme in a UEFI virtual machine (QEMU + OVMF)")
    theme_args(p)
    p.add_argument("--resolution", default="1920x1080", help="virtual screen size (default 1920x1080)")
    p.add_argument("--screenshot", metavar="PNG", help="save a screenshot and quit instead of opening a window")
    p.add_argument("--delay", type=float,
                   help="extra seconds to wait once the menu is drawn (default 1, 4 without KVM)")
    p.add_argument("--boot-timeout", type=int, default=300,
                   help="give up waiting for GRUB to start after this many seconds (default 300)")
    p.add_argument("--keys", help="keys to press before the screenshot, e.g. 'down down' or 'e'")
    p.add_argument("--timeout", type=int, default=30, help="menu countdown in seconds, -1 for none (default 30)")
    p.add_argument("--entry", action="append", metavar="TITLE:CLASSES",
                   help="menu entry to show, e.g. 'Ubuntu:ubuntu,os' (repeatable; '>' prefix makes a submenu)")

    p = sub.add_parser("install", help="install a theme into GRUB the way your distribution expects")
    p.add_argument("theme", help="theme directory (use customize first for archives)")
    p.add_argument("--variant", help=argparse.SUPPRESS)
    p.add_argument("--name", help="folder name under <grub>/themes (default: the theme folder name)")
    p.add_argument("--resolution", help="also set GRUB_GFXMODE, e.g. 1920x1080")
    p.add_argument("--dry-run", action="store_true", help="show every change without making any")

    p = sub.add_parser("uninstall", help="go back to the default GRUB look")
    p.add_argument("--name", help="also delete this theme folder from <grub>/themes")
    p.add_argument("--dry-run", action="store_true", help="show every change without making any")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    from . import check, customize, install, preview
    handlers = {"check": check.command, "customize": customize.command, "preview": preview.command,
                "install": install.install, "uninstall": install.uninstall}
    try:
        handlers[args.command](args)
    except KitError as e:
        error(str(e))
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
