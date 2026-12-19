"""Key specs, the same on every platform.

A key spec is "MODS, KEY" (config style, e.g. "CTRL ALT, C"), "MOD + KEY"
(Hyprland bind style, e.g. "CTRL + D") or a bare key ("F7"). Key names are
X11 keysym names ("Return", "space", "slash", "F7", "a"); each backend maps
them to what its platform uses.
"""

from __future__ import annotations

from .config import UserError

MODIFIERS = ("SHIFT", "CTRL", "ALT", "SUPER")
_MOD_ALIASES = {"CONTROL": "CTRL", "WIN": "SUPER", "LOGO": "SUPER", "MOD4": "SUPER"}

# Characters we can type, on a US keyboard layout. The streamed game runs on a
# remote PC that reads physical keys, so US-layout keys are what it expects.
_US_PLAIN = {
    " ": "space", "/": "slash", ".": "period", ",": "comma", "'": "apostrophe",
    "-": "minus", "=": "equal", ";": "semicolon", "[": "bracketleft",
    "]": "bracketright", "\\": "backslash", "`": "grave",
}
_US_SHIFTED = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8",
    "(": "9", ")": "0", "_": "minus", "+": "equal", ":": "semicolon",
    '"': "apostrophe", "?": "slash", "<": "comma", ">": "period",
    "{": "bracketleft", "}": "bracketright", "|": "backslash", "~": "grave",
}


def parse_key(spec: str) -> tuple[str, str]:
    """Split a key spec into (mods, key): ("CTRL ALT", "C"); "F7" has no mods."""
    spec = spec.strip()
    if "," in spec:
        mods, key = spec.rsplit(",", 1)
    elif "+" in spec.strip("+"):
        *mods_list, key = [p.strip() for p in spec.split("+")]
        mods = " ".join(mods_list)
    else:
        return "", spec
    return " ".join(mods.upper().split()), key.strip()


def modifiers(spec: str) -> tuple[list[str], str]:
    """(canonical modifiers, key) of a spec; raises on an unknown modifier."""
    mods, key = parse_key(spec)
    out = []
    for m in mods.split():
        canon = _MOD_ALIASES.get(m, m)
        if canon not in MODIFIERS:
            raise UserError(f"Unknown modifier {m!r} in {spec!r}: use SHIFT, CTRL, ALT or SUPER.")
        out.append(canon)
    return out, key


def same_key(a: str, b: str) -> bool:
    """True if two specs name the same combination ("CTRL ALT, D" == "Ctrl + Alt + D")."""
    (ma, ka), (mb, kb) = parse_key(a), parse_key(b)
    return (sorted(ma.split()), ka.upper()) == (sorted(mb.split()), kb.upper())


def text_to_keys(text: str) -> list[str]:
    """Key specs that type `text` on a US layout (ASCII only)."""
    keys = []
    for ch in text:
        if ch.isascii() and ch.isalnum():
            keys.append(f"SHIFT, {ch.lower()}" if ch.isupper() else ch)
        elif ch in _US_PLAIN:
            keys.append(_US_PLAIN[ch])
        elif ch in _US_SHIFTED:
            keys.append(f"SHIFT, {_US_SHIFTED[ch]}")
        else:
            raise UserError(f"Can't type the character {ch!r}: only US-keyboard ASCII is supported.")
    return keys
