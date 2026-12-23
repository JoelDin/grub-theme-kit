# grub-theme-kit

[![CI](https://github.com/JoelDin/grub-theme-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/JoelDin/grub-theme-kit/actions/workflows/ci.yml)
![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Check, customize, preview in a virtual machine, and safely install any GRUB theme.**

You can put your own photo, logo and title on any GRUB theme you download, and
see the result booting in a UEFI virtual machine before it touches your
bootloader. Installing uses the method your distribution expects, and a failure
during the install rolls the change back.

![Elegant theme customized with a photo of Praia de Esteiro and the coat of arms of Xove, booting in the preview VM](docs/screenshots/elegant-xove.jpg)

<sub>Real screenshot from `grub-theme-kit preview`: GRUB 2.12 booting through UEFI firmware in QEMU.
This is the Elegant theme rebuilt by the [Xove example](#example-concello-de-xove).</sub>

---

## Why

Most GRUB themes you find on GitHub or gnome-look come with an `install.sh`
that you are told to run as root. Each one edits `/etc/default/grub` in its own
way, guesses where GRUB lives, and finds out whether the theme works only when
you reboot. If it doesn't work, there's often no error at all. You just get the
old text menu, or a single line like `png: color type not supported`.

`grub-theme-kit` replaces that with four steps you can see and undo:

| Step | Command | What it does |
|---|---|---|
| 1 | `check` | Reads the theme the way GRUB will. Flags images GRUB's decoders refuse, missing files, fonts GRUB will never load, and syntax errors. `--fix` re-encodes broken images. |
| 2 | `customize` | Makes a copy of any theme (a folder or a downloaded `.tar.gz`/`.zip`) with your background, logo, title, fonts or any `theme.txt` property. The original is never modified. |
| 3 | `preview` | Boots the theme in a throw-away UEFI VM (QEMU + OVMF) with real GRUB. Opens a window you can use with the keyboard, or saves a screenshot. |
| 4 | `install` | Copies the theme to the right place for your distro, sets `GRUB_THEME`, then generates and validates the new `grub.cfg` before swapping it in. If anything fails, the old config is restored. `uninstall` reverts it. |

## Before and after

Both themes were downloaded unchanged, customized with one command each, and
captured with `grub-theme-kit preview --screenshot`.

| Downloaded | Customized |
|---|---|
| ![Elegant, stock](docs/screenshots/elegant-stock.jpg) <br><sub>[Elegant](https://github.com/vinceliuice/Elegant-grub2-themes) wave/window/left/dark</sub> | ![Elegant, Xove version](docs/screenshots/elegant-xove.jpg) <br><sub>[`examples/xove/build.sh`](examples/xove/build.sh)</sub> |
| ![Catppuccin Mocha, stock](docs/screenshots/catppuccin-stock.jpg) <br><sub>[Catppuccin](https://github.com/catppuccin/grub) Mocha, straight from the `.tar.gz`</sub> | ![Catppuccin Mocha, Xove version](docs/screenshots/catppuccin-xove.jpg) <br><sub>new background, logo, title and font ([command](#customize-a-downloaded-theme))</sub> |

## Quick start

```sh
git clone https://github.com/JoelDin/grub-theme-kit.git
cd grub-theme-kit
./grub-theme-kit --help          # runs from the clone, nothing to install
```

Update the clone with `git pull`.

Or install it with [pipx](https://pipx.pypa.io) (`sudo dnf install pipx`, `sudo apt install pipx` or
`sudo pacman -S python-pipx`):

```sh
pipx install https://github.com/JoelDin/grub-theme-kit/archive/refs/heads/main.zip
grub-theme-kit --help
sudo "$(command -v grub-theme-kit)" install my-theme     # root doesn't look in ~/.local/bin
```

Update it with `pipx upgrade grub-theme-kit`. The examples below run from the clone; with pipx, leave out the `./`.

It is for Linux only: Windows and macOS don't boot with GRUB.

Requirements: Python 3.8+ and GRUB's own tools, which a GRUB system already
has. Each command also needs a few extra packages:

| Needed for | Fedora | Debian / Ubuntu | Arch |
|---|---|---|---|
| `customize`, `check --fix` | `ImageMagick` | `imagemagick` (version 6's `convert` works too) | `imagemagick` |
| `customize --add-font` | `grub2-tools-extra` | `grub-common` | `grub` |
| `preview` | `qemu-system-x86 edk2-ovmf grub2-efi-x64-modules grub2-tools-extra` | `qemu-system-x86 ovmf grub-efi-amd64-bin` | `qemu-desktop edk2-ovmf grub` |
| `examples/xove` only | `inkscape git` | `inkscape git` | `inkscape git` |

`check` and `install` need nothing beyond Python and GRUB.

## The right way to install any GRUB theme from the internet

Here are all the steps, with what each one protects you from. Steps 2 to 5 are
one command each.

**1. Download, but don't run its installer yet.** Theme installers run as root
and edit your boot configuration. If you do want to use one, read it first.
You only need the folder that contains `theme.txt`.
`grub-theme-kit` works straight from the archive:

```sh
curl -L -o catppuccin.tar.gz https://github.com/catppuccin/grub/archive/refs/heads/main.tar.gz
./grub-theme-kit check catppuccin.tar.gz
# error: catppuccin.tar.gz contains 8 themes, pick one with --variant ...:
#   grub-main/src/catppuccin-frappe-grub-theme
#   ...
./grub-theme-kit check catppuccin.tar.gz --variant catppuccin-mocha-grub-theme
```

**2. Check it.** This catches the problems that otherwise only appear at boot,
such as a grey+alpha PNG, a progressive JPEG, a font in a folder `grub-mkconfig`
never loads, or a `theme.txt` that points to a file that doesn't exist.

**3. Make it yours (optional).** Use `customize` (see [below](#customize-a-downloaded-theme)).

**4. Preview it.** `./grub-theme-kit preview my-theme` opens a VM window
running real GRUB with your theme, at your resolution, with sample entries
(Fedora, a submenu, Windows, UEFI settings). Use the arrow keys, `e` and `c`
just like at boot. Close the window when you're done.

**5. Install it.**

```sh
sudo ./grub-theme-kit install my-theme --dry-run                   # shows the diff of /etc/default/grub
sudo ./grub-theme-kit install my-theme --resolution 1920x1080
```

**6. Reboot.** If you don't like it, run
`sudo ./grub-theme-kit uninstall --name my-theme`.

### What `install` does, in case you'd rather do it by hand

| | Fedora / RHEL / openSUSE | Debian / Ubuntu / Mint / Arch |
|---|---|---|
| Theme folder | `/boot/grub2/themes/NAME/` | `/boot/grub/themes/NAME/` |
| In `/etc/default/grub` | `GRUB_THEME="/boot/grub2/themes/NAME/theme.txt"` | `GRUB_THEME="/boot/grub/themes/NAME/theme.txt"` |
| Regenerate | `grub2-mkconfig -o /boot/grub2/grub.cfg` | `grub-mkconfig -o /boot/grub/grub.cfg` (Debian/Ubuntu: `update-grub`) |

These details are easy to get wrong, and `install` handles each one:

- **`GRUB_TERMINAL_OUTPUT="console"`** is the default on Fedora and disables
  graphics entirely, so no theme can ever show. `install` changes it to
  `gfxterm`. A `GRUB_TERMINAL=console` line, which overrides it, is commented out.
- **Never edit `grub.cfg`.** It is regenerated on every kernel update, and hand
  edits disappear. `install` changes `/etc/default/grub` and regenerates instead.
- **Never run `grub2-mkconfig -o /boot/efi/EFI/fedora/grub.cfg`.** Since
  Fedora 34, that file is a small stub that loads `/boot/grub2/grub.cfg`.
  `install` warns you if your EFI partition holds a full config instead.
- **Overrides in `/etc/default/grub.d/*.cfg`** (common on Ubuntu) are read last
  and win. `install` tells you if one of them sets the theme or the terminal.
- **A hidden menu** (`GRUB_TIMEOUT_STYLE=hidden` or `GRUB_TIMEOUT=0`, the Ubuntu
  default on single-OS machines) means you never see the theme. `install`
  tells you how to bring the menu back.
- The new `grub.cfg` is written to a temporary file first and checked with
  `grub-script-check`. It must actually contain the theme before it replaces
  the old one, which is kept as `grub.cfg.grub-theme-kit.bak`, next to a
  timestamped backup of `/etc/default/grub`.

## Commands

### `check`

```console
$ ./grub-theme-kit check some-theme
:: background background.png is 640x480; GRUB stretches it to the screen, so photos look best at your exact resolution (GRUB_GFXMODE)
:: 78 images, 1 fonts, 3 components checked
warning: theme.txt line 29: font 'Ubuntu Regular 18' is not in the theme (theme fonts: Unifont Regular 16); GRUB falls back to its default font
error: background.png: interlaced PNG (GRUB: 'png: interlace method not supported')
error: icons/arch.png: grey+alpha PNG (GRUB: 'png: color type not supported')
error: 2 error(s) in some-theme. Image errors can be repaired with: grub-theme-kit check --fix

$ ./grub-theme-kit check some-theme --fix
...
ok some-theme looks good to GRUB (1 warning(s))
```

`check` reads image headers itself, so it needs only Python. `--fix`
re-encodes the files that GRUB can't read, in place, using ImageMagick.

### Customize a downloaded theme

```sh
./grub-theme-kit customize catppuccin.tar.gz --variant catppuccin-mocha-grub-theme \
    -o xove-mocha --resolution 1920x1080 \
    --background "Cantís de Papel.jpg" --darken 55 --blur 2 \
    --replace-image logo.png=examples/xove/coat-of-arms.svg \
    --title "Concello de Xove" --title-color "#cdd6f4" \
    --add-font /usr/share/fonts/rsms-inter-fonts/Inter-Bold.ttf:36
```

| Option | Effect |
|---|---|
| `--background IMAGE` | Any format ImageMagick reads (JPEG, PNG, WebP...). Cropped to fill `--resolution` exactly and saved as a baseline JPEG GRUB can read. |
| `--darken PERCENT`, `--blur SIGMA` | Keep the menu readable over a busy or bright photo. |
| `--logo IMAGE` | Adds a logo (SVG is rendered sharply at the final size). `--logo-size` is a percentage of the screen height. `--logo-position` takes `top`, `center`, `bottom`, the four corners, or raw GRUB coordinates such as `10%,40%-80`. |
| `--replace-image FILE=IMAGE` | Swaps one of the theme's own images (its logo, a panel...) and keeps its canvas size, so the layout doesn't move. `--replace-scale 80` leaves a margin. |
| `--title TEXT`, `--title-color`, `--title-font` | The text GRUB draws above the menu. |
| `--add-font FILE.ttf:SIZE` | Converts a TTF/OTF font into GRUB's `.pf2` format and reports the name to use. With `--title`, the first added font becomes the title font. |
| `--set KEY=VALUE` | Sets any global `theme.txt` property, e.g. `--set desktop-color=#1e1e2e`. |

The output is built in `OUTPUT.partial` and renamed only when everything,
including the final `check --fix`, has succeeded.

### `preview`

```sh
./grub-theme-kit preview my-theme                                   # interactive window
./grub-theme-kit preview my-theme --screenshot shot.png             # headless, for docs and CI
./grub-theme-kit preview my-theme --screenshot e.png --keys "down down"   # press keys first
./grub-theme-kit preview my-theme --entry "Ubuntu:ubuntu,os" --entry "Windows:windows,os"
```

`--entry TITLE:CLASSES` sets the menu. The classes pick the icon from the
theme's `icons/` folder, just as the `--class` options in a real `grub.cfg`
do. Start a title with `>` to make it a submenu.

Screenshots don't depend on guessed timings. GRUB prints a marker on the VM's
serial port just before it draws the menu, and the tool waits for it (up to
`--boot-timeout`, 300 s by default), then for the screen to stop changing. With
KVM a screenshot takes about 4 seconds. Without KVM it still works, just more
slowly.

### `install` / `uninstall`

```sh
sudo ./grub-theme-kit install DIR [--name NAME] [--resolution WxH] [--dry-run]
sudo ./grub-theme-kit uninstall [--name NAME] [--dry-run]
```

## How it works

### How GRUB draws a theme

```mermaid
flowchart LR
    A["/etc/default/grub<br>GRUB_THEME=..."] -->|grub-mkconfig| B["grub.cfg<br>loadfont *.pf2<br>insmod png jpeg<br>terminal_output gfxterm<br>set theme=..."]
    B -->|at boot| C["gfxmenu reads theme.txt"]
    C --> D["PNG / JPEG / TGA decoders"]
    C --> E[".pf2 fonts"]
    C --> F["icons/&lt;class&gt;.png"]
```

`theme.txt` has *global properties* (`desktop-image: "bg.png"`, `title-text`...)
and *components* (`+ boot_menu { ... }`, `+ label { ... }`, `+ image { ... }`)
positioned with expressions such as `left = 50%-240`. GRUB reads it with its
own small parsers and decoders. They are much stricter than any image viewer,
which is why a theme that looks perfect in your file manager can still fail at
boot:

| | GRUB accepts | GRUB refuses (the whole theme is dropped) |
|---|---|---|
| PNG | RGB or RGBA, 8 or 16 bit. Palette (PNG8) only since GRUB 2.12 | greyscale (with or without alpha), interlaced, palette on GRUB 2.06 and older (Debian 12, Ubuntu 22.04) |
| JPEG | baseline, 8-bit, 1 or 3 components, 4:4:4 / 4:2:2 / 4:2:0 | progressive, CMYK, 12-bit |
| Any image | the decoder named by the extension (case does not matter) | a PNG saved as `.jpg` (GRUB picks the decoder from the name), WebP, SVG, GIF |
| Fonts | `.pf2` files next to `theme.txt` or in `f/` | `.ttf`/`.otf`, and `.pf2` in any other subfolder (`grub-mkconfig` never loads them) |

These rules come from GRUB 2.12's own decoders
(`grub-core/video/readers/png.c` and `jpeg.c`) and `util/grub.d/00_header.in`,
and `check` applies exactly them.

A font that can't be found doesn't cause an error. GRUB silently uses its
built-in font instead, which is why `check` warns about it.

### How the preview VM works

`preview` never touches your bootloader:

1. It writes a `grub.cfg` with the same commands `grub-mkconfig` would
   generate for a themed menu, plus sample entries, and checks it with
   `grub-script-check`.
2. `grub-mkstandalone` builds a single `BOOTX64.EFI` with the theme, the config
   and `unicode.pf2` packed inside it.
3. That file goes on a virtual FAT disk (QEMU's `vvfat`) as `EFI/BOOT/BOOTX64.EFI`,
   the fallback path any UEFI firmware boots.
4. QEMU boots it with OVMF, the UEFI firmware used by real virtual machines,
   on a display set to your resolution. This is the same path GRUB takes on a
   real PC.
5. For `--screenshot`, GRUB's serial output goes to a file. The tool waits for
   the "ready" marker that GRUB prints there, then uses QEMU's control socket
   (QMP) to wait until the screen stops changing, press any `--keys` and save
   the screen.

## Example: Concello de Xove

[`examples/xove/build.sh`](examples/xove/build.sh) rebuilds the theme at the top
of this page: [Elegant](https://github.com/vinceliuice/Elegant-grub2-themes)
with a photo of Xove (Lugo, Galicia) in its frame, the municipal coat of arms
instead of the mountains, and `CONCELLO DE XOVE` instead of the author's
`VINCE` label.

```sh
examples/xove/build.sh ~/Pictures/esteiro.jpg             # -> build/Elegant-xove
./grub-theme-kit preview build/Elegant-xove
sudo ./grub-theme-kit install build/Elegant-xove --resolution 1920x1080
```

It also shows how to handle themes that bake things into their images, which
no generic option can do for you:

- **Elegant's frame is part of the background.** The rounded frame, dark panel
  and blurred halo are drawn by an SVG that embeds the photo. Replacing
  `background.jpg` would lose them, so the script renders that SVG again with
  your photo (Inkscape).
- **"VINCE" is painted into `info.png`.** The script clears that box and writes
  the new text with ImageMagick, using coordinates scaled for the 1080p, 2k and
  4k assets (`SCREEN=2k`).

Everything else comes from the generic `customize` command. Elegant is pinned
to a known commit so the coordinates keep matching its images. To brand it
for another town, club or company, change `TEXT=` and `LOGO=`.

## Extras: Linux first, then Windows, then "Advanced options"

With `GRUB_DISABLE_SUBMENU=false`, older kernels and rescue mode move into an
"Advanced options" submenu. But `grub-mkconfig` lists Windows (`30_os-prober`)
*after* that submenu. [`extras/10_linux_windows`](extras/10_linux_windows) runs
both scripts and reorders their output: Linux, Windows, Advanced options, UEFI
settings.

> [!WARNING]
> This changes how your menu is generated, not just how it looks. It needs
> `GRUB_ENABLE_BLSCFG=false` (Fedora builds BLS entries at boot time, so they
> can't be reordered), `GRUB_DISABLE_OS_PROBER=true` and `chmod -x
> /etc/grub.d/10_linux`. Run `sudo grub2-mkconfig | less` (without `-o`, which
> changes nothing) and read the output before writing it, and keep a live USB
> at hand.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Plain text menu, no theme | `GRUB_TERMINAL_OUTPUT="console"` or the theme on a partition GRUB can't read | `install` handles both |
| Boot stops at `error: ... not found` / `Press any key to continue...` | the theme names a file that is missing, or an image GRUB can't decode | press a key to get the text menu, then fix the theme with `check` (see below) |
| `png: color type not supported` | palette or grey+alpha PNG | `grub-theme-kit check --fix THEME` |
| `png: interlace method not supported` | interlaced PNG | `check --fix` |
| `error: file '/boot/grub/themes/...' not found` | wrong `GRUB_THEME` path, or the theme was deleted | reinstall, or `uninstall` |
| Fonts look tiny or all the same | the theme names a font it doesn't ship, so GRUB falls back | `check` lists them. Add the font with `customize --add-font`. |
| Stretched background | the image doesn't match the screen | `customize --resolution WxH --background ...` and `install --resolution WxH` |
| The theme disappeared after an update | something regenerated `grub.cfg` without your `GRUB_THEME` (e.g. a `grub.d/*.cfg` override) | the `install` warnings name the file |
| Windows boots first and the GRUB menu never shows | Windows Boot Manager moved to the top of the UEFI boot order (common after Windows updates) | `sudo efibootmgr` to see the order, then `sudo efibootmgr -o <grub>,<windows>,...` |

### If something goes wrong at boot

A broken theme never makes your system unbootable, but it does stop the
automatic boot. GRUB shows the error and waits:

![GRUB error: file not found, Press any key to continue](docs/screenshots/broken-theme-error.jpg)

Press any key and you get GRUB's plain text menu, where every entry still
works:

![GRUB 2.12 text menu after the theme failed to load](docs/screenshots/broken-theme-fallback.jpg)

<sub>Both screenshots come from `grub-theme-kit preview` with a theme whose background was deleted.</sub>

Once you're in your system, run `sudo ./grub-theme-kit uninstall` (or repair
the theme with `check --fix` and install it again). From a live USB, mount your
root partition, restore the backup with
`cp /etc/default/grub.grub-theme-kit-*.bak /etc/default/grub`, and regenerate
`grub.cfg` from a chroot.

## Development

```sh
python3 -m unittest discover -s tests -v     # image tests need ImageMagick 7
```

The `install` tests run against a fake root (`GRUB_THEME_KIT_ROOT`) with
stand-ins for `grub-mkconfig`, including a failing one to prove the rollback
works. CI runs the tests, `ruff` and `shellcheck` on Fedora, and on Ubuntu it
downloads a real theme, customizes it and boots it in the preview VM.

```
grub-theme-kit           launcher (no install needed)
grubthemekit/
  theme.py               theme.txt parser and editor (keeps comments and layout)
  images.py              header-level PNG/JPEG/TGA checks matching GRUB's decoders
  check.py               the linter
  customize.py           background, logo, title, fonts, image swaps
  preview.py             standalone GRUB EFI + QEMU/OVMF + QMP screenshots
  install.py             distro-aware install / uninstall with rollback
examples/xove/           worked example on top of Elegant
extras/10_linux_windows  optional menu reordering
```

## Credits and licenses

- Code: [MIT](LICENSE).
- Coat of arms of Xove: [File:Xove.svg](https://commons.wikimedia.org/wiki/File:Xove.svg)
  by Abraham Vázquez, public domain.
- Photos used in the screenshots, both from Wikimedia Commons under
  [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/):
  [Praia de Esteiro](https://commons.wikimedia.org/wiki/File:Praia_de_Esteiro._Xuances._Xove._Galiza.jpg) by Lmbuga, and
  [Cantís de Papel](https://commons.wikimedia.org/wiki/File:Cant%C3%ADs_de_Papel.016_-_Mor%C3%A1s_(Xove).jpg)
  by Fernando Losada Rodríguez. The screenshots that contain them are shared
  under the same license.
- Themes shown: [Elegant](https://github.com/vinceliuice/Elegant-grub2-themes) by
  vinceliuice (GPL-3.0) and [Catppuccin for GRUB](https://github.com/catppuccin/grub)
  (MIT). Neither is redistributed here: the example downloads Elegant when you run it.
