"""`grub-theme-kit install` / `uninstall`: the safe, distribution-aware way to switch GRUB themes.

What it does, in order, stopping at the first problem:

1. Checks the theme (a broken theme is never installed).
2. Copies it to <grub dir>/themes/<name>, where GRUB can read it at boot
   (/boot/grub2 on Fedora/RHEL/openSUSE, /boot/grub on Debian/Ubuntu/Arch).
3. Backs up /etc/default/grub and sets GRUB_THEME (plus GRUB_GFXMODE, and
   GRUB_TERMINAL_OUTPUT if it was forcing the text console).
4. Generates the new grub.cfg into a temporary file with grub-mkconfig,
   validates it with grub-script-check, and only then swaps it in, keeping
   the previous grub.cfg as a backup. If anything fails, /etc/default/grub
   is restored and grub.cfg is left untouched.

grub.cfg itself is never edited by hand: it is regenerated on every kernel
update, so hand edits silently disappear.

For tests, GRUB_THEME_KIT_ROOT points every system path at a fake root.
"""

import difflib
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .check import check_theme, print_report
from .util import KitError, grub_tool, info, ok, parse_resolution, warn

ROOT = Path(os.environ.get("GRUB_THEME_KIT_ROOT", "/"))
STAMP = time.strftime("%Y%m%d-%H%M%S")


def sys_path(path):
    """A system path inside ROOT, and the same path as the running system sees it."""
    return ROOT / path.lstrip("/")


def visible(path):
    return "/" + str(Path(path).relative_to(ROOT))


def detect_grub_dir():
    # Fedora-style systems may also have a stray /boot/grub (some theme installers create it),
    # but their GRUB reads /boot/grub2, so that one wins.
    for d in ("/boot/grub2", "/boot/grub"):
        if os.path.isdir(sys_path(d)):
            return sys_path(d)
    raise KitError("no /boot/grub2 or /boot/grub directory: is GRUB the bootloader of this system? "
                   "(systemd-boot and rEFInd do not use GRUB themes)")


def efi_stub_notes():
    """On UEFI, the grub.cfg on the EFI partition is usually a 3-line stub that loads the real one."""
    for cfg in sorted(sys_path("/boot/efi/EFI").glob("*/grub.cfg")) if os.path.isdir(sys_path("/boot/efi/EFI")) else []:
        try:
            text = cfg.read_text(errors="replace")
        except OSError:
            continue
        if "configfile" not in text and len(text) > 2000:
            warn(f"{visible(cfg)} is a full config, not a stub: this machine may boot from it instead of the "
                 "one generated here (common on Fedora < 34). Check before rebooting.")


# --- /etc/default/grub -------------------------------------------------------

def get_var(text, key):
    """The value the shell would end up with: the last assignment wins."""
    values = re.findall(rf"^\s*{key}=(.*)$", text, re.M)
    return values[-1].strip().strip("\"'") if values else None


def set_var(text, key, value):
    line = f'{key}="{value}"'
    pattern = re.compile(rf"^\s*{key}=.*$", re.M)
    if pattern.search(text):
        return pattern.sub(lambda _: line, text)
    commented = re.compile(rf"^\s*#\s*{key}=.*$", re.M).search(text)
    if commented:  # put it right under the commented example, where people look for it
        return text[:commented.end()] + "\n" + line + text[commented.end():]
    return text.rstrip("\n") + "\n" + line + "\n"


def disable_var(text, key, why):
    return re.sub(rf"^(\s*{key}=.*)$", rf"#\1  # {why}", text, flags=re.M)


def plan_default_grub(text, theme_txt, resolution):
    text = set_var(text, "GRUB_THEME", theme_txt)
    if "console" in (get_var(text, "GRUB_TERMINAL") or ""):
        # GRUB_TERMINAL overrides GRUB_TERMINAL_OUTPUT, and "console" means no graphics at all.
        text = disable_var(text, "GRUB_TERMINAL", "disabled by grub-theme-kit: forces text mode")
    output = get_var(text, "GRUB_TERMINAL_OUTPUT")
    if output and "gfxterm" not in output:
        text = set_var(text, "GRUB_TERMINAL_OUTPUT", "gfxterm")
    if resolution:
        w, h = parse_resolution(resolution)
        text = set_var(text, "GRUB_GFXMODE", f"{w}x{h},auto")
    return text


def menu_visibility_notes(text):
    style = get_var(text, "GRUB_TIMEOUT_STYLE")
    timeout = get_var(text, "GRUB_TIMEOUT")
    if style == "hidden" or timeout == "0":
        warn("your menu is hidden (GRUB_TIMEOUT_STYLE=hidden or GRUB_TIMEOUT=0), so the theme will rarely show. "
             "Hold Shift (BIOS) or press Esc (UEFI) while booting, or set GRUB_TIMEOUT_STYLE=menu and "
             "GRUB_TIMEOUT=5")
    if get_var(text, "GRUB_BACKGROUND"):
        info("GRUB_BACKGROUND is set; it is ignored while a theme is active")
    dropins = sys_path("/etc/default/grub.d")
    if os.path.isdir(dropins):
        for f in sorted(dropins.glob("*.cfg")):
            body = f.read_text(errors="replace")
            for key in ("GRUB_THEME", "GRUB_TERMINAL", "GRUB_TERMINAL_OUTPUT", "GRUB_GFXMODE"):
                if get_var(body, key) is not None:
                    warn(f"{visible(f)} also sets {key} and is read after /etc/default/grub: it wins")


def show_diff(old, new, name):
    diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"{name} (now)", f"{name} (new)",
                                     lineterm="", n=1))
    print("\n".join(diff) if diff else f"{name}: no change", flush=True)


# --- grub.cfg ----------------------------------------------------------------

def tool_for(grub_dir, base):
    """Use the tools that belong to the GRUB that owns grub_dir (grub2-* for /boot/grub2)."""
    return grub_tool(base, prefer=grub_dir.name)


def regenerate(grub_dir, expect_theme):
    cfg = grub_dir / "grub.cfg"
    new = grub_dir / f"grub.cfg.new-{STAMP}"
    mkconfig = tool_for(grub_dir, "mkconfig")
    info(f"running {Path(mkconfig).name} -o {visible(new)}")
    proc = subprocess.run([mkconfig, "-o", str(new)], capture_output=True, text=True)
    try:
        if proc.returncode != 0:
            raise KitError(f"{Path(mkconfig).name} failed:\n{proc.stderr.strip()}")
        check = subprocess.run([tool_for(grub_dir, "script-check"), str(new)], capture_output=True, text=True)
        if check.returncode != 0:
            raise KitError(f"the generated grub.cfg does not pass grub-script-check:\n{check.stdout}{check.stderr}")
        generated = new.read_text(errors="replace")
        if expect_theme and "set theme=" not in generated:
            raise KitError("grub-mkconfig ignored GRUB_THEME (is the theme on a filesystem GRUB can read, and "
                           "GRUB_TERMINAL_OUTPUT not 'console'?). Nothing was changed.")
        if expect_theme is False and "set theme=" in generated:
            raise KitError("a theme is still configured (look for GRUB_THEME in /etc/default/grub.d)")
        if cfg.exists():
            shutil.copy2(cfg, grub_dir / "grub.cfg.grub-theme-kit.bak")
        os.replace(new, cfg)
    finally:
        if new.exists():
            new.unlink()
    ok(f"{visible(cfg)} regenerated (previous one kept as grub.cfg.grub-theme-kit.bak)")


def _apply(default_grub, old_text, new_text, grub_dir, expect_theme):
    backup = default_grub.with_name(f"grub.grub-theme-kit-{STAMP}.bak")
    shutil.copy2(default_grub, backup)
    default_grub.write_text(new_text)
    info(f"updated /etc/default/grub (backup: {visible(backup)})")
    try:
        regenerate(grub_dir, expect_theme)
    except BaseException:
        default_grub.write_text(old_text)
        warn("restored /etc/default/grub; your boot configuration is unchanged")
        raise


def _require_root(dry_run):
    if not dry_run and "GRUB_THEME_KIT_ROOT" not in os.environ and os.geteuid() != 0:
        raise KitError("installing changes your bootloader: run it with sudo (or try --dry-run first)")


def install(args):
    _require_root(args.dry_run)
    src = Path(args.theme).expanduser().resolve()
    if src.name == "theme.txt":
        src = src.parent
    if not (src / "theme.txt").is_file():
        raise KitError(f"{src} has no theme.txt (for archives, run customize or extract it first)")
    report = check_theme(src)
    print_report(report, src)

    name = args.name or src.name
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", name):
        raise KitError(f"theme name '{name}' should only use letters, digits and . _ + - (no spaces)")
    grub_dir = detect_grub_dir()
    dest = grub_dir / "themes" / name
    default_grub = sys_path("/etc/default/grub")
    if not default_grub.is_file():
        raise KitError("/etc/default/grub not found")
    old_text = default_grub.read_text()
    new_text = plan_default_grub(old_text, f"{visible(dest)}/theme.txt", args.resolution)

    info(f"GRUB directory: {visible(grub_dir)}  (config tool: {Path(tool_for(grub_dir, 'mkconfig')).name})")
    info(f"theme goes to:  {visible(dest)}")
    menu_visibility_notes(new_text)
    efi_stub_notes()
    if args.dry_run:
        show_diff(old_text, new_text, "/etc/default/grub")
        info("dry run: nothing was changed")
        return

    if dest.resolve() == src:
        raise KitError("the theme is already in place; to re-apply it, install from another folder")
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    os.chmod(dest, 0o755)
    ok(f"copied theme to {visible(dest)}")
    _apply(default_grub, old_text, new_text, grub_dir, expect_theme=True)
    ok(f"installed '{name}'. Reboot to see it. To undo: sudo grub-theme-kit uninstall --name {name}")


def uninstall(args):
    _require_root(args.dry_run)
    grub_dir = detect_grub_dir()
    default_grub = sys_path("/etc/default/grub")
    old_text = default_grub.read_text()
    new_text = disable_var(old_text, "GRUB_THEME", "disabled by grub-theme-kit uninstall")
    dest = grub_dir / "themes" / args.name if args.name else None
    if args.dry_run:
        show_diff(old_text, new_text, "/etc/default/grub")
        if dest:
            info(f"would delete {visible(dest)}")
        info("dry run: nothing was changed")
        return
    if new_text != old_text:
        _apply(default_grub, old_text, new_text, grub_dir, expect_theme=False)
    else:
        info("no GRUB_THEME in /etc/default/grub")
    if dest and dest.is_dir():
        shutil.rmtree(dest)
        ok(f"deleted {visible(dest)}")
    ok("GRUB will use its default look from the next boot")
