"""Reading and editing GRUB gfxmenu theme files (theme.txt).

The format, as GRUB's theme_loader.c reads it:

    # comment
    desktop-image: "background.png"      <- global property  (name: value)
    + boot_menu {                         <- component
        left = 30%                        <- component property  (name = value)
        item_font = "DejaVu Sans 16"
        + label { text = "nested" }       <- vbox/hbox/canvas may nest children
    }

Edits are done on the original text so comments and formatting survive.
"""

import re
from dataclasses import dataclass, field

from .util import KitError

KNOWN_COMPONENTS = {
    "label", "image", "vbox", "hbox", "canvas", "progress_bar",
    "circular_progress", "boot_menu", "list",
}

# Properties whose value is an image file (or a "name_*.png" pixmap pattern).
IMAGE_PROPERTIES = {
    "desktop-image", "terminal-box", "file", "selected_item_pixmap_style",
    "item_pixmap_style", "menu_pixmap_style", "scrollbar_frame", "scrollbar_thumb",
    "bar_style", "highlight_style", "center_bitmap", "tick_bitmap",
}

# Properties whose value is a font name such as "DejaVu Sans Bold 16".
FONT_PROPERTIES = {"title-font", "message-font", "terminal-font", "item_font", "selected_item_font", "font"}

# The suffixes GRUB substitutes for "*" in a pixmap style pattern (gui_util/gfxmenu styled box).
PIXMAP_PARTS = ("nw", "n", "ne", "w", "c", "e", "sw", "s", "se")


@dataclass
class Prop:
    name: str
    value: str
    line: int
    component: tuple = ()  # path of component types, () for global properties


@dataclass
class Theme:
    text: str
    props: list = field(default_factory=list)
    components: list = field(default_factory=list)  # (type, line)
    errors: list = field(default_factory=list)

    def global_props(self):
        return [p for p in self.props if not p.component]

    def get_global(self, name):
        for p in self.global_props():
            if p.name == name:
                return p.value
        return None


_TOKEN = re.compile(
    r'''(?P<ws>[ \t\r]+)|(?P<nl>\n)|(?P<str>"(?:[^"\\\n]|\\.)*")'''
    r'''|(?P<punct>[+{}=:])|(?P<word>[^\s{}=:"]+)'''
)
# A "#" starts a comment only as the first thing on a line ("color = #fff" is a value).
_COMMENT = re.compile(r"[ \t\r]*#[^\n]*"
)


def _tokens(text):
    line = 1
    pos = 0
    at_line_start = True
    while pos < len(text):
        if at_line_start:
            at_line_start = False
            c = _COMMENT.match(text, pos)
            if c:
                pos = c.end()
                continue
        m = _TOKEN.match(text, pos)
        if not m:  # an unterminated string or a stray quote
            yield ("bad", text[pos:text.find("\n", pos) if "\n" in text[pos:] else None], line)
            nxt = text.find("\n", pos)
            if nxt < 0:
                return
            pos = nxt
            continue
        kind = m.lastgroup
        value = m.group()
        if kind == "nl":
            yield ("nl", value, line)
            line += 1
            at_line_start = True
        elif kind != "ws":
            yield (kind, value, line)
        pos = m.end()


def _unquote(value):
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return re.sub(r"\\(.)", r"\1", value[1:-1])
    return value


def parse(text):
    theme = Theme(text=text)
    stack = []
    toks = list(_tokens(text))
    i = 0

    def rest_of_line(j):
        """Global property values run to the end of the line (quotes optional)."""
        parts = []
        while j < len(toks) and toks[j][0] != "nl":
            parts.append(toks[j][1])
            j += 1
        return " ".join(parts), j

    while i < len(toks):
        kind, value, line = toks[i]
        if kind == "nl":
            i += 1
        elif kind == "bad":
            theme.errors.append(f"line {line}: unterminated string: {value.strip()}")
            i += 1
        elif kind == "punct" and value == "+":
            if i + 2 < len(toks) and toks[i + 1][0] == "word" and toks[i + 2][1] == "{":
                ctype = toks[i + 1][1]
                if ctype not in KNOWN_COMPONENTS:
                    theme.errors.append(f"line {line}: unknown component '+ {ctype}'")
                theme.components.append((ctype, line))
                stack.append(ctype)
                i += 3
            else:
                theme.errors.append(f"line {line}: expected '+ component_name {{'")
                i += 1
        elif kind == "punct" and value == "}":
            if not stack:
                theme.errors.append(f"line {line}: '}}' without a matching '{{'")
            else:
                stack.pop()
            i += 1
        elif kind == "word" and i + 1 < len(toks) and toks[i + 1][1] in (":", "="):
            sep = toks[i + 1][1]
            if stack:
                if sep != "=":
                    theme.errors.append(f"line {line}: component properties use '=', not ':' ({value})")
                if i + 2 < len(toks) and toks[i + 2][0] in ("str", "word"):
                    theme.props.append(Prop(value, _unquote(toks[i + 2][1]), line, tuple(stack)))
                    i += 3
                else:
                    theme.errors.append(f"line {line}: property '{value}' has no value")
                    i += 2
            else:
                if sep != ":":
                    theme.errors.append(f"line {line}: global properties use ':', not '=' ({value})")
                raw, i = rest_of_line(i + 2)
                theme.props.append(Prop(value, _unquote(raw.strip()), line, ()))
        else:
            theme.errors.append(f"line {line}: unexpected '{value}'")
            i += 1

    if stack:
        theme.errors.append(f"end of file: {len(stack)} component(s) not closed with '}}' ({', '.join(stack)})")
    return theme


# --- Editing ----------------------------------------------------------------

def _quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def set_global(text, name, value):
    """Set a global property, replacing it if present or adding it before the first component."""
    theme = parse(text)
    lines = text.split("\n")
    new_line = f"{name}: {_quote(value)}"
    for p in theme.global_props():
        if p.name == name:
            lines[p.line - 1] = new_line
            return "\n".join(lines)
    first_component = min((line for _, line in theme.components), default=None)
    if first_component is None:
        return text.rstrip("\n") + "\n" + new_line + "\n"
    lines.insert(first_component - 1, new_line)
    return "\n".join(lines)


def append_component(text, ctype, props, comment=None):
    body = "\n".join(f"  {k} = {_quote(v) if not re.fullmatch(r'[-+*/%0-9.a-z_]+', v) else v}"
                     for k, v in props.items())
    block = f"\n{'# ' + comment + chr(10) if comment else ''}+ {ctype} {{\n{body}\n}}\n"
    return text.rstrip("\n") + "\n" + block


def referenced_images(theme):
    """(property, value, line) for every property that names an image or pixmap pattern."""
    return [p for p in theme.props if p.name in IMAGE_PROPERTIES and p.value]


def referenced_fonts(theme):
    return [p for p in theme.props if p.name in FONT_PROPERTIES and p.value]


def require_valid(theme, path):
    if theme.errors:
        raise KitError(f"{path} does not parse:\n  " + "\n  ".join(theme.errors))
