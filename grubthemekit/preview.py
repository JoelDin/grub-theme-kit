"""`grub-theme-kit preview`: boot the theme in a throw-away UEFI virtual machine.

Your real bootloader is never involved. A standalone GRUB EFI binary is built
with the theme packed inside it, put on a virtual FAT disk and booted by QEMU
with OVMF (UEFI firmware), which is exactly how GRUB starts on a real PC. The
menu entries are fake: choosing one prints a message and goes back to the menu.
"""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from .check import check_theme, print_report, theme_fonts
from .util import KitError, grub_tool, info, need, ok, parse_resolution, resolve_theme, run, warn

# (firmware code, variables template) for the usual distro packages.
OVMF_CANDIDATES = [
    ("/usr/share/edk2/ovmf/OVMF_CODE.fd", "/usr/share/edk2/ovmf/OVMF_VARS.fd"),  # Fedora
    ("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd"),  # Debian, Ubuntu
    ("/usr/share/OVMF/OVMF_CODE.fd", "/usr/share/OVMF/OVMF_VARS.fd"),
    ("/usr/share/edk2/x64/OVMF_CODE.4m.fd", "/usr/share/edk2/x64/OVMF_VARS.4m.fd"),  # Arch
    ("/usr/share/edk2-ovmf/x64/OVMF_CODE.fd", "/usr/share/edk2-ovmf/x64/OVMF_VARS.fd"),
    ("/usr/share/qemu/ovmf-x86_64-code.bin", "/usr/share/qemu/ovmf-x86_64-vars.bin"),  # openSUSE
]

FONT_CANDIDATES = ["/usr/share/grub/unicode.pf2", "/usr/share/grub2/unicode.pf2", "/boot/grub2/fonts/unicode.pf2",
                   "/boot/grub/fonts/unicode.pf2"]

# Printed on the VM's serial port right before the menu, so screenshots wait for GRUB
# itself instead of guessing how long the firmware takes (minutes on slow CI machines).
READY = "GRUB-THEME-KIT-READY"

DEFAULT_ENTRIES = [
    "Fedora Linux:fedora,gnu-linux,gnu,os",
    ">Advanced options for Fedora Linux:submenu",
    "Windows Boot Manager:windows,os",
    "UEFI Firmware Settings:efi",
]


def find_ovmf():
    env_code, env_vars = os.environ.get("OVMF_CODE"), os.environ.get("OVMF_VARS")
    if env_code:
        return env_code, env_vars
    for code, vars_ in OVMF_CANDIDATES:
        if Path(code).is_file():
            return code, vars_ if Path(vars_).is_file() else None
    raise KitError("UEFI firmware (OVMF) not found. Install edk2-ovmf (Fedora/Arch) or ovmf (Debian/Ubuntu), "
                   "or point OVMF_CODE/OVMF_VARS at the .fd files")


def _entry_cfg(spec, indent=""):
    title, _, classes = spec.partition(":")
    cls = " ".join(f"--class {c.strip()}" for c in classes.split(",") if c.strip())
    return (f'{indent}menuentry "{title}" {cls} {{\n'
            f'{indent}  echo "grub-theme-kit preview: nothing to boot, going back to the menu..."\n'
            f'{indent}  sleep 2\n{indent}}}\n')


def grub_cfg(theme_dir, width, height, timeout, entries):
    loaded, _ = theme_fonts(theme_dir)
    fonts = "".join(f"loadfont $prefix/themes/preview/{rel.as_posix()}\n" for rel in loaded.values())
    menu = ""
    for spec in entries:
        if spec.startswith(">"):  # a submenu holding two sample entries
            title, _, classes = spec[1:].partition(":")
            cls = " ".join(f"--class {c}" for c in classes.split(",") if c)
            menu += (f'submenu "{title}" {cls} {{\n'
                     + _entry_cfg("Linux (newest kernel):gnu-linux,os", "  ")
                     + _entry_cfg("Linux (rescue mode):gnu-linux,os", "  ") + "}\n")
        else:
            menu += _entry_cfg(spec)
    # The same commands grub-mkconfig's 00_header writes for a themed menu.
    return f"""set pager=0
insmod all_video
insmod gfxterm
insmod gfxmenu
insmod png
insmod jpeg
insmod tga
insmod font
insmod echo
insmod sleep
insmod serial
serial --unit=0 --speed=115200
terminal_output serial
echo {READY}
if [ -f $prefix/fonts/unicode.pf2 ]; then loadfont $prefix/fonts/unicode.pf2; fi
{fonts}set gfxmode={width}x{height},auto
set gfxpayload=keep
terminal_output gfxterm
set theme=$prefix/themes/preview/theme.txt
export theme
set timeout_style=menu
set timeout={timeout}
{menu}"""


def build_esp(theme_dir, workdir, width, height, timeout, entries):
    esp = workdir / "esp"
    (esp / "EFI" / "BOOT").mkdir(parents=True)
    cfg = workdir / "grub.cfg"
    cfg.write_text(grub_cfg(theme_dir, width, height, timeout, entries))
    run([grub_tool("script-check"), cfg])
    grafts = [f"boot/grub/grub.cfg={cfg}", f"boot/grub/themes/preview={theme_dir}"]
    font = next((f for f in FONT_CANDIDATES if os.access(f, os.R_OK)), None)
    if font:
        grafts.append(f"boot/grub/fonts/unicode.pf2={font}")
    else:
        warn("unicode.pf2 not found: text using GRUB's fallback font will not show")
    run([grub_tool("mkstandalone"), "-O", "x86_64-efi", "-o", esp / "EFI" / "BOOT" / "BOOTX64.EFI",
         "--locales=", "--themes=", "--fonts=",
         "--modules=part_gpt fat all_video gfxterm gfxmenu png jpeg tga font echo sleep serial", *grafts])
    return esp


class QMP:
    """The bare minimum of QEMU's JSON control protocol: screenshots and key presses."""

    def __init__(self, path, timeout=30):
        deadline = time.time() + timeout
        while True:
            try:
                self.sock = socket.socket(socket.AF_UNIX)
                self.sock.connect(str(path))
                break
            except OSError as err:
                if time.time() > deadline:
                    raise KitError("QEMU did not start (no control socket)") from err
                time.sleep(0.2)
        self.file = self.sock.makefile("rw")
        self._read()  # greeting
        self.cmd("qmp_capabilities")

    def _read(self):
        while True:
            line = self.file.readline()
            if not line:
                raise KitError("QEMU closed the control socket")
            msg = json.loads(line)
            if "event" not in msg:
                return msg

    def cmd(self, name, **arguments):
        self.file.write(json.dumps({"execute": name, "arguments": arguments}) + "\n")
        self.file.flush()
        reply = self._read()
        if "error" in reply:
            raise KitError(f"QEMU {name}: {reply['error'].get('desc')}")
        return reply.get("return")

    def key(self, name):
        self.cmd("send-key", keys=[{"type": "qcode", "data": name}])
        time.sleep(0.4)


def wait_for_grub(serial_log, proc, timeout):
    """Wait for the marker GRUB prints just before switching to the themed menu."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise KitError("QEMU exited before GRUB started")
        if serial_log.exists() and READY in serial_log.read_text(errors="replace"):
            return True
        time.sleep(0.25)
    return False


def wait_until_drawn(qmp, workdir, extra):
    """GRUB decodes the theme's images after the marker: wait until the screen stops changing."""
    previous = None
    deadline = time.time() + 60
    while time.time() < deadline:
        time.sleep(0.5)
        shot = workdir / "probe.ppm"
        qmp.cmd("screendump", filename=str(shot))
        data = shot.read_bytes()
        if data == previous:
            break
        previous = data
    time.sleep(extra)


def command(args):
    theme_dir, tmp_theme = resolve_theme(args.theme, args.variant)
    width, height = parse_resolution(args.resolution)
    qemu = need("qemu-system-x86_64")
    code, vars_template = find_ovmf()
    report = check_theme(theme_dir)
    if report.errors:
        warn("the theme has errors; the preview shows what GRUB does with them")
        for e in report.errors:
            warn(f"ERROR: {e}")

    workdir = Path(tempfile.mkdtemp(prefix="grub-theme-preview-"))
    proc = None
    try:
        esp = build_esp(theme_dir, workdir, width, height, args.timeout, args.entry or DEFAULT_ENTRIES)
        cmd = [qemu, "-machine", "q35", "-m", "512", "-net", "none", "-no-user-config",
               "-drive", f"if=pflash,format=raw,readonly=on,file={code}"]
        if vars_template:
            shutil.copy(vars_template, workdir / "vars.fd")
            cmd += ["-drive", f"if=pflash,format=raw,file={workdir / 'vars.fd'}"]
        cmd += ["-drive", f"format=raw,file=fat:rw:{esp}",
                "-vga", "none", "-device", f"VGA,edid=on,xres={width},yres={height}",
                "-qmp", f"unix:{workdir / 'qmp.sock'},server=on,wait=off"]
        kvm = os.access("/dev/kvm", os.R_OK | os.W_OK)
        if kvm:
            cmd += ["-enable-kvm", "-cpu", "host"]
        delay = args.delay if args.delay is not None else (1 if kvm else 4)

        if not args.screenshot:
            info(f"booting {theme_dir.name} at {width}x{height}; close the window to finish")
            subprocess.run([str(c) for c in cmd])
            return

        serial_log = workdir / "serial.log"
        cmd += ["-display", "none", "-serial", f"file:{serial_log}"]
        proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        qmp = QMP(workdir / "qmp.sock")
        info(f"booting {theme_dir.name} at {width}x{height}" + ("" if kvm else " (no KVM: slow)"))
        if not wait_for_grub(serial_log, proc, args.boot_timeout):
            warn(f"GRUB did not start within {args.boot_timeout}s; the screenshot shows whatever is on screen")
        else:
            wait_until_drawn(qmp, workdir, delay)
        for key in args.keys.split() if args.keys else []:
            qmp.key(key)
        time.sleep(1 if args.keys else 0)
        out = Path(args.screenshot).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        qmp.cmd("screendump", filename=str(out), format="png")
        qmp.cmd("quit")
        proc.wait(timeout=10)
        ok(f"screenshot saved to {out}")
    finally:
        if proc and proc.poll() is None:
            proc.kill()
        if proc and proc.returncode not in (0, None, -9) and proc.stderr:
            err = proc.stderr.read().strip()
            if err:
                warn(f"QEMU: {err}")
        shutil.rmtree(workdir, ignore_errors=True)
        if tmp_theme:
            shutil.rmtree(tmp_theme, ignore_errors=True)
    if report.errors:
        print_report(report, theme_dir)
