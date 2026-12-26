"""Scene registry for Engine 3: names, argument specs, safe normalisation and lazy building.

Kept free of numpy/Pillow imports so the API process can validate scripts without
the render dependencies. kit.py (and the renderer) is imported only when a scene
is actually built inside the media worker.
"""
from __future__ import annotations

from .colors import color_rgb, normalize_color

POSES = ["stand", "up", "point", "hold", "shrug", "down", "both"]
PROPS = ["cup", "phone", "phonecheck", "house", "bag", "jar", "box"]
COLORS = ["WHITE", "GREY", "YEL"]

# Argument kinds: str, short (short label), int, num, bool, pose, prop, color
SCENE_SPECS: dict[str, dict[str, str]] = {
    "one": {"header": "short", "pose": "pose", "prop": "prop", "prop_label": "short",
            "tagtxt": "short", "walk": "bool", "bounce": "bool", "hcol": "color"},
    "two": {"header": "short", "ltag": "short", "rtag": "short", "lpose": "pose", "rpose": "pose",
            "lprop": "prop", "rprop": "prop", "lpl": "short", "rpl": "short",
            "divider": "bool", "rbounce": "bool", "hcol": "color"},
    "circle_people": {"header": "short", "n": "int", "mid": "short"},
    "big": {"main": "str", "sub": "str", "col": "color"},
    "count": {"v0": "num", "v1": "num", "header": "short", "sub": "str", "fmt": "str", "col": "color"},
    "vs": {"lname": "short", "lval": "num", "rname": "short", "rval": "num", "header": "short",
           "fmt": "str", "rcol": "color"},
    "bars": {"header": "short", "n": "int", "growth": "num", "flat": "bool", "arrow_on": "bool"},
    "dots": {"n": "int", "header": "short", "cols": "int", "fill_to": "int"},
    "calendar": {"header": "short", "days": "int", "mark": "int", "slip": "int"},
    "wave": {"header": "short", "dip_at": "num", "label_dip": "short"},
    "race": {"header": "short", "a": "num", "b": "num", "a2": "num", "b2": "num",
             "back": "bool", "winner": "bool", "tagtxt": "short"},
    "jar": {"header": "short", "fill": "num", "label": "short", "who": "bool", "coins": "int"},
    "leaky": {"header": "short", "leak": "bool", "label": "short"},
    "bridge": {"header": "short", "planks": "int", "walk": "bool"},
    "stairs": {"header": "short", "steps": "int", "reach": "int", "stop": "bool"},
    "rocket": {"header": "short", "lift": "bool"},
    "axe": {"header": "short", "sharp": "bool"},
    "bamboo": {"header": "short", "grow": "bool", "years": "short"},
    "shovels": {"header": "short", "crowd": "int", "seller": "bool"},
}

SCENE_NAMES = list(SCENE_SPECS)

# Safe generic scenes used when the model names an unknown scene or too few types.
FALLBACK_SCENES: list[tuple[str, dict]] = [
    ("one", {"header": "LISTEN", "pose": "point", "hcol": "YEL"}),
    ("big", {"main": "REMEMBER THIS"}),
    ("count", {"v0": 0, "v1": 100, "header": "THE NUMBER"}),
    ("bars", {"header": "GROWTH", "n": 8, "growth": 1.27}),
    ("two", {"header": "YOU VS THEM", "ltag": "TODAY", "rtag": "LATER", "divider": True}),
    ("jar", {"header": "SAVE FIRST", "fill": 0.9}),
    ("dots", {"n": 20, "header": "1 IN 5", "fill_to": 4}),
    ("leaky", {"header": "MONEY LEAKS", "leak": True}),
]

# Compact catalog for the script writer prompt.
SCENE_CATALOG = [
    "one(header, pose: stand|up|point|hold|shrug|down|both, prop: cup|phone|phonecheck|house|bag|jar|box, prop_label, tagtxt)",
    "two(header, ltag, rtag, lpose, rpose, lprop, rprop, divider)",
    "circle_people(header, n, mid)",
    "big(main, sub)  # huge text, main under 18 chars, max 3 per video",
    "count(v0, v1, header, sub, fmt)  # number counts up, fmt e.g. \"${:,.0f}\" or \"{:.0f}\"",
    "vs(lname, lval, rname, rval, header, fmt)",
    "bars(header, n, growth, flat, arrow_on)",
    "dots(n, header, cols, fill_to)",
    "calendar(header, days, mark, slip)",
    "wave(header, dip_at, label_dip)",
    "race(header, a, b, a2, b2, back, winner, tagtxt)",
    "jar(header, fill 0-1, label, who, coins)",
    "leaky(header, leak, label)",
    "bridge(header, planks, walk)",
    "stairs(header, steps, reach, stop)",
    "rocket(header, lift)",
    "axe(header, sharp)",
    "bamboo(header, grow, years)",
    "shovels(header, crowd, seller)",
]


def scene_name(name: object) -> str | None:
    """Match a model-provided scene name to a kit scene name (None when unknown)."""
    if not isinstance(name, str):
        return None
    key = name.strip().lower().replace("-", "_").replace(" ", "_")
    if key in SCENE_SPECS:
        return key
    # allow "one(...)" or "kit.one" style names
    if "(" in key:
        key = key.split("(", 1)[0]
    key = key.rsplit(".", 1)[-1]
    return key if key in SCENE_SPECS else None


def _coerce(kind: str, value: object) -> object:
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    if kind == "int":
        try:
            return int(round(float(value)))
        except (TypeError, ValueError):
            return None
    if kind == "num":
        if isinstance(value, bool):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    if kind == "pose":
        text = str(value or "").strip().lower()
        return text if text in POSES else None
    if kind == "prop":
        text = str(value or "").strip().lower()
        return text if text in PROPS else None
    if kind == "color":
        # Only valid hex codes, full PIL colour names or known aliases. Short or
        # unknown names are dropped here so Pillow never sees a broken colour.
        return normalize_color(value)
    if kind == "short":
        if value is None:
            return None
        text = str(value).strip()
        return text[:26] if text else None
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def clean_args(name: str, raw: object) -> dict:
    """Keep only known arguments with safe types. Unknown or invalid values are dropped."""
    if not isinstance(raw, dict):
        return {}
    spec = SCENE_SPECS[name]
    out: dict = {}
    for key, value in raw.items():
        key = str(key).strip().lower()
        if key not in spec:
            continue
        coerced = _coerce(spec[key], value)
        if coerced is None:
            continue
        out[key] = coerced
    # required-ish sanity limits so odd model values never crash kit.py
    if name == "big":
        out.setdefault("main", "READ THIS")
        if len(str(out["main"])) > 22:
            out["main"] = str(out["main"])[:22]
    if name == "dots":
        out["n"] = max(1, min(95, int(out.get("n", 20))))
        out["cols"] = max(1, min(19, int(out.get("cols", 19))))
    if name == "bars":
        out["n"] = max(1, min(14, int(out.get("n", 8))))
        g = float(out.get("growth", 1.27))
        out["growth"] = max(0.5, min(1.8, g))
    if name == "calendar":
        out["days"] = max(1, min(35, int(out.get("days", 30))))
        out["mark"] = max(0, min(out["days"], int(out.get("mark", 0))))
    if name == "race":
        for k in ("a", "b", "a2", "b2"):
            if k in out:
                out[k] = max(0.0, min(30.0, float(out[k])))
    if name == "jar":
        out["fill"] = max(0.0, min(1.0, float(out.get("fill", 0.9))))
        out["coins"] = max(1, min(6, int(out.get("coins", 4))))
    if name == "stairs":
        out["steps"] = max(2, min(9, int(out.get("steps", 7))))
        out["reach"] = max(1, min(out["steps"], int(out.get("reach", out["steps"]))))
    if name == "bridge":
        out["planks"] = max(2, min(12, int(out.get("planks", 8))))
    if name == "shovels":
        out["crowd"] = max(1, min(5, int(out.get("crowd", 4))))
    if name == "circle_people":
        out["n"] = max(3, min(8, int(out.get("n", 5))))
    if name == "wave":
        out["dip_at"] = max(0.05, min(0.8, float(out.get("dip_at", 0.3))))
    if name == "count" and "fmt" in out:
        fmt = str(out["fmt"])
        if fmt.count("{") != 1 or fmt.count("}") != 1:
            out.pop("fmt")
    if name == "vs" and "fmt" in out:
        fmt = str(out["fmt"])
        if fmt.count("{") != 1 or fmt.count("}") != 1:
            out.pop("fmt")
    return out


def build_scene(name: str, raw_args: object):
    """Return fn(d, t, du) for kit.py. Never raises for bad args: falls back to a safe scene."""
    from . import kit  # lazy: pulls numpy/Pillow only in the renderer process
    resolved = scene_name(name)
    if resolved is None:
        resolved = "one"
        raw_args = {"header": "LISTEN", "pose": "point", "hcol": "YEL"}
    def prepared(values: dict) -> dict:
        out = dict(values)
        for color_key in ("col", "hcol", "rcol"):
            if color_key in out:
                out[color_key] = color_rgb(out[color_key], kit.WHITE)
        return out

    args = prepared(clean_args(resolved, raw_args))
    builder = getattr(kit, resolved)
    try:
        return builder(**args)
    except Exception:
        fallback_name, fallback_args = FALLBACK_SCENES[0]
        # Map the fallback colours too: never pass a name string to Pillow.
        return getattr(kit, fallback_name)(**prepared(fallback_args))
