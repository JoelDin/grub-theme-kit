#!/usr/bin/env bash
# Builds the "Concello de Xove" GRUB theme shown in the README:
#
#   Elegant (wave / window / left / dark) by vinceliuice, with
#   - a photo of your choice inside the picture frame,
#   - the coat of arms of Xove instead of the mountains logo,
#   - "CONCELLO DE XOVE" instead of the author's "VINCE" label.
#
# Usage:  examples/xove/build.sh PHOTO [OUTPUT_DIR]
#
# Settings (environment variables):
#   SCREEN=1080p|2k|4k        Elegant's asset size              (default 1080p)
#   DARKEN=30                 darken the photo by this percent  (default 30)
#   TEXT="CONCELLO DE XOVE"   label written over "VINCE"
#   LOGO=path/to/logo.svg     logo shown in the frame           (default: coat of arms)
#
# Needs: git, ImageMagick 7, Inkscape, Python 3, GRUB tools (for the check).
#
# It is also a worked example of customizing a theme that bakes things into its
# images: most of it is the generic `grub-theme-kit customize`, plus two steps
# only this theme needs (re-rendering its framed background and rewriting the
# text painted in info.png).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KIT="$HERE/../../grub-theme-kit"

PHOTO="${1:?usage: $0 PHOTO [OUTPUT_DIR]}"
OUT="${2:-$HERE/../../build/Elegant-xove}"
SCREEN="${SCREEN:-1080p}"
DARKEN="${DARKEN:-30}"
TEXT="${TEXT:-CONCELLO DE XOVE}"
LOGO="${LOGO:-$HERE/coat-of-arms.svg}"

# Elegant is pinned so the coordinates below keep matching its images.
ELEGANT_REPO="https://github.com/vinceliuice/Elegant-grub2-themes.git"
ELEGANT_COMMIT="f8a8d41c8f306f8bdfae41db1a425cf0a2451477"
ELEGANT="${XDG_CACHE_HOME:-$HOME/.cache}/grub-theme-kit/Elegant-grub2-themes"

case "$SCREEN" in
  1080p) SCALE=1 ;;
  2k) SCALE=1.5 ;;
  4k) SCALE=2 ;;
  *) echo "SCREEN must be 1080p, 2k or 4k" >&2; exit 1 ;;
esac
px() { awk -v v="$1" -v s="$SCALE" 'BEGIN { printf "%d", v * s + 0.5 }'; }

for tool in git magick inkscape python3; do
  command -v "$tool" >/dev/null || { echo "missing: $tool" >&2; exit 1; }
done
[[ -f "$PHOTO" ]] || { echo "photo not found: $PHOTO" >&2; exit 1; }

# 1. A pinned, untouched copy of Elegant (kept in ~/.cache, never modified).
if [[ ! -d "$ELEGANT/.git" ]]; then
  echo ":: downloading Elegant-grub2-themes"
  mkdir -p "$(dirname "$ELEGANT")"
  git clone --quiet --filter=blob:none "$ELEGANT_REPO" "$ELEGANT"
fi
git -C "$ELEGANT" cat-file -e "$ELEGANT_COMMIT^{commit}" 2>/dev/null || git -C "$ELEGANT" fetch --quiet origin
git -C "$ELEGANT" -c advice.detachedHead=false checkout --quiet "$ELEGANT_COMMIT"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 2. The stock variant, made by Elegant's own generator (it installs nothing).
echo ":: generating Elegant wave/window/left/dark/$SCREEN"
(cd "$ELEGANT" && ./generate.sh -d "$WORK/gen" -t wave -p window -i left -c dark -s "$SCREEN" -l default >/dev/null)
THEME="$WORK/gen/Elegant-wave-window-left-dark"

# 3. Theme-specific: Elegant's background is not just a picture. The frame, the
#    dark panel and the blurred halo are drawn by an SVG that embeds the photo,
#    so swapping background.jpg would lose them. Render that SVG with our photo.
echo ":: rendering the framed background with $(basename "$PHOTO")"
cp "$ELEGANT/backgrounds/backgrounds-wave.svg" "$WORK/frame.svg"
magick "${PHOTO}[0]" -auto-orient -resize 1920x1080^ -gravity center -extent 1920x1080 \
  -fill black -colorize "$DARKEN%" -quality 95 "$WORK/background-wave.jpeg"
inkscape --export-id=background-wave-window-left-dark --export-id-only --export-dpi=96 \
  --export-filename="$WORK/background.png" "$WORK/frame.svg" >/dev/null 2>&1

# 4. Theme-specific: "VINCE" is painted inside info.png. Clear that box and write our text.
FONT="$(fc-match -f '%{file}' 'Inter:bold' 2>/dev/null || true)"
[[ "$FONT" == *Inter* ]] || echo "warning: Inter Bold not installed, using ${FONT:-the default ImageMagick font}" >&2
magick "$THEME/info.png" \
  \( -size "$(px 170)x$(px 50)" xc:none \) -geometry "+$(px 355)+$(px 175)" -compose Copy -composite \
  -compose Over ${FONT:+-font "$FONT"} -pointsize "$(px 26)" -fill white -gravity northwest \
  -annotate "+$(px 364)+$(px 186)" "$TEXT" PNG32:"$THEME/info.png"

# 5. Everything else is the generic tool: new background, logo swapped inside
#    its 448x448 canvas (at 80% so it clears the text below), every image checked and fixed for GRUB.
"$KIT" customize "$THEME" -o "$OUT" --force \
  --background "$WORK/background.png" \
  --replace-image "logo.png=$LOGO" --replace-scale 80

cat <<EOF

Theme ready in $OUT
  preview it:  $KIT preview "$OUT"
  install it:  sudo $KIT install "$OUT" --name Elegant-xove --resolution 1920x1080
EOF
