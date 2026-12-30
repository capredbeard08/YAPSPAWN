"""Engine 2 regression runner.

Reports PASS/FAIL for the five regression checks:
  HEADER_RESET, TOKEN_ATOMICITY, SAFE_BOUNDS, ENTITY_ACCURACY, SINGLE_ARC

Render checks run on the real scene-plan builder, the real caption chunker and
real fixture words (or out/caption-timing.json when it exists).  Engine checks
run on negative and positive script fixtures through engine2_validation.
The browser check check_render.cjs checks the rendered engine itself.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from build_scene_plan import build_scene_plan  # noqa: E402
from caption_chunks import build_captions  # noqa: E402

DEFAULT_SAFE = {"left": 72, "right": 1008, "top": 173, "bottom": 1498}
FIXTURE_WORDS_TEXT = (
    "The line covers 56 , 583 square kilometres and 1.2 km of track crosses 67 % of this hot desert ground ."
)
CAPTION_FIXTURE_TEXT = "Incomprehensible paleogeographic reconstructions dramatically reappeared unexpectedly ."
UNIT_WORDS = {
    "km", "km2", "km²", "kilometre", "kilometres", "kilometer", "kilometers",
    "m", "metre", "metres", "meter", "meters", "cm", "mm", "mi", "mile", "miles",
    "ft", "feet", "inch", "inches", "kg", "g", "ha", "hectare", "hectares",
    "percent", "pct", "°", "degrees",
}


def _timed_words(text: str) -> list[dict]:
    words = []
    for index, word in enumerate(text.split()):
        start = round(index * 0.32, 3)
        words.append({"start": start, "end": round(start + 0.28, 3), "word": word})
    return words


def _load_validation():
    path = ROOT.parent / "backend" / "app" / "engine2_validation.py"
    spec = importlib.util.spec_from_file_location("engine2_validation", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _anchor(layer: dict) -> tuple:
    if layer.get("lon") is not None:
        return ("geo", round(float(layer["lon"]), 3), round(float(layer["lat"]), 3))
    return ("screen", round(float(layer.get("x", 0.5)), 3), round(float(layer.get("y", 0.4)), 3))


def check_header_reset(film: dict) -> tuple[bool, list[dict]]:
    fade = float(film.get("headerFade", 0.35))
    intervals = []
    for layer in film.get("layers", []):
        if layer.get("type") != "title":
            continue
        start = float(layer.get("in", 0))
        end = float(layer["out"]) + fade if "out" in layer else float("inf")
        intervals.append((start, end, _anchor(layer), layer.get("text", "")))
    failures = []
    for i in range(len(intervals)):
        for j in range(i + 1, len(intervals)):
            a, b = intervals[i], intervals[j]
            if a[2] != b[2]:
                continue
            if max(a[0], b[0]) < min(a[1], b[1]) - 1e-6:
                failures.append({"a": a[3], "b": b[3], "a_window": [a[0], a[1]], "b_window": [b[0], b[1]], "anchor": a[2]})
    return not failures, failures


def _camera_at(camera: list[dict], t: float) -> dict:
    keys = sorted(camera, key=lambda key: key["t"])
    if not keys:
        return {"lon": 0, "lat": 0, "span": 120, "rot": 0}
    if t <= keys[0]["t"]:
        return keys[0]
    if t >= keys[-1]["t"]:
        return keys[-1]
    for left, right in zip(keys, keys[1:]):
        if left["t"] <= t <= right["t"]:
            span = right["t"] - left["t"]
            u = (t - left["t"]) / span if span > 1e-9 else 1
            values = {}
            for key in ("lon", "lat", "span", "rot"):
                values[key] = float(left.get(key, 0)) + (float(right.get(key, 0)) - float(left.get(key, 0))) * u
            return values
    return keys[-1]


def _project(lon: float, lat: float, cam: dict, width: int, height: int) -> tuple[float, float]:
    k = width / max(1e-6, float(cam["span"]))
    x = (lon - float(cam["lon"])) * k
    y = -(lat - float(cam["lat"])) * k
    rot = float(cam.get("rot", 0)) * 3.141592653589793 / 180
    cos_r, sin_r = __import__("math").cos(rot), __import__("math").sin(rot)
    return width / 2 + x * cos_r - y * sin_r, height / 2 + x * sin_r + y * cos_r


def _boxes_inside(box: dict, safe: dict, eps: float = 0.75) -> bool:
    return (box["x"] >= safe["left"] - eps and box["y"] >= safe["top"] - eps and
            box["x"] + box["w"] <= safe["right"] + eps and box["y"] + box["h"] <= safe["bottom"] + eps)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def check_safe_bounds(film: dict, captions: list[list]) -> tuple[bool, list[dict]]:
    width, height = (int(film.get("size", [1080, 1920])[0]), int(film.get("size", [1080, 1920])[1]))
    scale = width / 1080
    safe = film.get("safeArea") or {key: round(value * scale) for key, value in DEFAULT_SAFE.items()}
    failures: list[dict] = []
    camera = film.get("camera", [])
    # Map callouts
    for layer in film.get("layers", []):
        if layer.get("type") != "label":
            continue
        size = float(layer.get("size", 38)) * scale
        box_w = len(str(layer.get("text", ""))) * size * 0.64 + size * 0.84
        box_h = size * 1.52
        start = float(layer.get("in", 0))
        end = float(layer.get("out", film.get("duration", 0)))
        for step in range(9):
            t = start + (end - start) * step / 8 if end > start else start
            px, py = _project(float(layer["lon"]), float(layer["lat"]), _camera_at(camera, t), width, height)
            box = {"x": px - box_w / 2, "y": py - box_h / 2, "w": box_w, "h": box_h}
            if film.get("safeArea"):
                if box_w > safe["right"] - safe["left"] or box_h > safe["bottom"] - safe["top"]:
                    failures.append({"kind": "label-too-large", "text": layer.get("text"), "t": round(t, 3)})
                    continue
                box = {"x": _clamp(box["x"], safe["left"], safe["right"] - box_w),
                       "y": _clamp(box["y"], safe["top"], safe["bottom"] - box_h), "w": box_w, "h": box_h}
            else:
                margin = 10 * scale
                box = {"x": _clamp(box["x"], margin, max(margin, width - box_w - margin)),
                       "y": _clamp(box["y"], margin, max(margin, height - box_h - margin)), "w": box_w, "h": box_h}
            if not _boxes_inside(box, safe):
                failures.append({"kind": "label", "text": layer.get("text"), "t": round(t, 3), "box": box})
                break
    # Captions
    caption_size = float(film.get("captionSize", 54)) * scale
    caption_y = height * _clamp(float(film.get("captionY", 0.68)), 0.58, 0.72)
    safe_w = max(1, safe["right"] - safe["left"])
    for cue in captions:
        text = str(cue[2] if len(cue) > 2 else "")
        words = text.split()
        if not words:
            continue
        gap = caption_size * 0.26
        natural_w = sum(len(word) * caption_size * 0.62 for word in words) + gap * (len(words) - 1)
        max_w = safe_w if film.get("safeArea") else width * 0.88
        size = caption_size
        total_w = natural_w
        if total_w > max_w:
            size *= max_w / total_w
            total_w = max_w
        cy = caption_y
        if film.get("safeArea"):
            cy = _clamp(cy, safe["top"] + size * 0.62, safe["bottom"] - size * 0.62)
        box = {"x": width / 2 - total_w / 2, "y": cy - size * 0.62, "w": total_w, "h": size * 1.24}
        if not _boxes_inside(box, safe):
            failures.append({"kind": "caption", "text": text, "box": box, "safe": safe})
    return not failures, failures


def _atomic_phrases(word_timings: list[dict]) -> list[str]:
    raw = [str(item.get("word") or "").strip() for item in word_timings]
    raw = [word for word in raw if word]
    # Join glued number halves from Whisper, such as "2" + ",060" or "1" + ".2".
    joined: list[str] = []
    for word in raw:
        if joined and re.search(r"\d$", joined[-1].strip("\"\u201c\u201d\u2018\u2019")) and re.fullmatch(r"[,.\u060c]\d+", word.strip("\"\u201c\u201d\u2018\u2019")):
            joined[-1] += word
        else:
            joined.append(word)
    raw = joined
    phrases: list[str] = []
    index = 0
    while index < len(raw):
        core = raw[index].strip("\"“”‘’").strip()
        if not re.search(r"\d", core):
            index += 1
            continue
        text = core
        cursor = index + 1

        def piece(i: int) -> str:
            return raw[i].strip("\"“”‘’").strip()

        while cursor < len(raw):
            nxt = piece(cursor)
            if nxt in {",", ".", "،"} and cursor + 1 < len(raw):
                after = piece(cursor + 1)
                if re.fullmatch(r"\d+", after) and text[-1:].isdigit():
                    text += nxt + after
                    cursor += 2
                    continue
            if text[-1:] in {",", "."} and re.fullmatch(r"\d+", nxt):
                text += nxt
                cursor += 1
                continue
            if nxt in {"%", "％"} and text[-1:].isdigit():
                text += "%"
                cursor += 1
                continue
            if text[-1:].isdigit() or text.endswith("%"):
                unit = nxt.rstrip(",.;:!?")
                if unit.casefold() in UNIT_WORDS:
                    text += " " + unit
                    cursor += 1
                    continue
            break
        # Only check meaningful compounds: comma numbers, decimals/percents or number+unit.
        if "," in text or "." in text or "%" in text or " " in text:
            phrases.append(text)
        index = cursor
    return phrases


def check_token_atomicity(word_timings: list[dict], captions: list[list]) -> tuple[bool, list[dict]]:
    failures: list[dict] = []
    cue_texts = [str(cue[2] if len(cue) > 2 else "") for cue in captions]
    for phrase in _atomic_phrases(word_timings):
        pattern = re.compile(r"(?<![\d.,])" + re.escape(phrase).replace(r"\ ", r"\s+") + r"(?![\d])")
        if not any(pattern.search(text) for text in cue_texts):
            failures.append({"kind": "split-atomic-token", "phrase": phrase})
    for index in range(len(cue_texts) - 1):
        left_words = cue_texts[index].split()
        right_words = cue_texts[index + 1].split()
        if not left_words or not right_words:
            continue
        last, first = left_words[-1], right_words[0]
        if ((re.search(r"\d,$", last) and re.match(r"^\d", first)) or
                (re.search(r"\d$", last) and re.match(r"^(?:\d{3}|%|" + "|".join(sorted(UNIT_WORDS)) + r")$", first, re.IGNORECASE))):
            failures.append({"kind": "split-at-cue-boundary", "left": cue_texts[index], "right": cue_texts[index + 1]})
        if (re.search(r"\d+\.$", last) or re.search(r"\d+\.\d$", last)) and re.match(r"^\d", first):
            failures.append({"kind": "split-decimal", "left": cue_texts[index], "right": cue_texts[index + 1]})
    return not failures, failures


def check_entity_accuracy() -> tuple[bool, list[dict]]:
    validation = _load_validation()
    source = (
        "Bir Tawil is a small disputed territory between Egypt and Sudan. "
        "The Egyptian administration holds the area north of the border, while Sudan claims the land to the south."
    )
    good = {"sentences": [
        {"text": "Bir Tawil sits between Egypt and Sudan, yet neither country claims it.", "title": "Why nobody claims Bir Tawil", "country": None},
        {"text": "Egypt and Sudan both avoid this dry territory.", "title": "What hides inside Bir Tawil?", "country": "Egypt"},
    ]}
    bad = {"sentences": [
        {"text": "Bir Tawill sits between Egipt and Sudan.", "title": "Why nobody claims Bir Tawill", "country": "Suddan"},
        {"text": "The Egyptian administration holds the area.", "title": "What hides inside Bir Tawil?", "country": "Egypt"},
    ]}
    countries = {"Egypt", "Sudan", "Bir Tawil"}
    good_problems = validation.entity_accuracy_problems(good, source, "Bir Tawil", "Bir Tawil", countries)
    bad_problems = validation.entity_accuracy_problems(bad, source, "Bir Tawil", "Bir Tawil", countries)
    failures = []
    if good_problems:
        failures.append({"kind": "false-positive", "problems": good_problems})
    for expected in ("Tawill", "Egipt", "Suddan"):
        if not any(expected in problem for problem in bad_problems):
            failures.append({"kind": "missed-entity", "entity": expected, "problems": bad_problems})
    return not failures, failures


def check_single_arc() -> tuple[bool, list[dict]]:
    validation = _load_validation()
    source = (
        "Bir Tawil is a small disputed territory between Egypt and Sudan, and the border line runs through dry desert. "
        "The area covers about 2,060 square kilometres, and almost nobody lives there. "
        "The national football team plays its home matches in a large modern stadium every Friday."
    )
    good = {"sentences": [
        {"text": "Bir Tawil sits between Egypt and Sudan, yet neither country claims the desert.", "title": "Why nobody claims Bir Tawil",
         "source_quote": "Bir Tawil is a small disputed territory between Egypt and Sudan"},
        {"text": "This dry desert border covers only a small area where almost nobody lives.",
         "source_quote": "The area covers about 2,060 square kilometres, and almost nobody lives there"},
        {"text": "So Bir Tawil remains a border nobody claims.", "title": "Why nobody claims Bir Tawil",
         "source_quote": "Bir Tawil is a small disputed territory between Egypt and Sudan"},
    ]}
    bad = {"sentences": [
        {"text": "Bir Tawil sits between Egypt and Sudan, yet neither country claims the desert.", "title": "Why nobody claims Bir Tawil",
         "source_quote": "Bir Tawil is a small disputed territory between Egypt and Sudan"},
        {"text": "The national football team plays in a large modern stadium every Friday.",
         "source_quote": "The national football team plays its home matches in a large modern stadium every Friday"},
        {"text": "So Bir Tawil remains a border nobody claims.", "title": "Why nobody claims Bir Tawil",
         "source_quote": "Bir Tawil is a small disputed territory between Egypt and Sudan"},
    ]}
    good_problems = validation.single_arc_problems(good, source, "Bir Tawil", "Bir Tawil")
    bad_problems = validation.single_arc_problems(bad, source, "Bir Tawil", "Bir Tawil")
    failures = []
    if good_problems:
        failures.append({"kind": "false-positive", "problems": good_problems})
    if not any("trivia detour" in problem for problem in bad_problems):
        failures.append({"kind": "missed-trivia", "problems": bad_problems})
    return not failures, failures


def _resolve_spec_path(spec_path: Path | None) -> Path:
    if spec_path is None:
        for candidate in (ROOT / "film-spec.json", ROOT / "regression-fixture.json", ROOT / "scene-plan.example.json"):
            if candidate.exists():
                spec_path = candidate
                break
    assert spec_path is not None
    return spec_path


def _load_spec(spec_path: Path | None) -> tuple[dict, dict]:
    path = _resolve_spec_path(spec_path)
    spec = json.loads(path.read_text(encoding="utf-8"))
    if spec.get("scene_plan"):
        film = build_scene_plan(spec)
        if film is not None:
            return spec, film
    return spec, spec["film"]


def _load_film(spec_path: Path | None) -> dict:
    return _load_spec(spec_path)[1]


def _load_words_and_captions(timing_path: Path | None) -> tuple[list[dict], list[list]]:
    if timing_path is None:
        default = ROOT / "out" / "caption-timing.json"
        if default.exists():
            timing_path = default
    if timing_path and timing_path.exists():
        data = json.loads(timing_path.read_text(encoding="utf-8"))
        return data.get("words", []), data.get("captions", [])
    fixture_words = _timed_words(FIXTURE_WORDS_TEXT)
    fixture_duration = round(fixture_words[-1]["end"] + 0.12, 3)
    fixture_captions = build_captions(fixture_words, fixture_duration)
    # Add one wide caption fixture so SAFE_BOUNDS tests the long-cue case too.
    wide_words = _timed_words(CAPTION_FIXTURE_TEXT)
    wide_captions = build_captions(wide_words, round(wide_words[-1]["end"] + 0.12, 3))
    return fixture_words, fixture_captions + wide_captions


def _check_actual_script(spec: dict, film: dict) -> tuple[list[dict], list[dict]]:
    """Check the real film script against its source when the spec carries source_text."""
    source_text = spec.get("source_text")
    if not isinstance(source_text, str) or not source_text.strip():
        return [], []
    validation = _load_validation()
    scenes = (spec.get("scene_plan") or {}).get("scenes") or []
    sentences = []
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        sentences.append({
            "text": scene.get("narration_excerpt", ""),
            "title": scene.get("title", ""),
            "country": scene.get("country"),
            "source_quote": scene.get("source_quote"),
        })
    title = str(spec.get("source_title") or spec.get("topic") or "")
    draft = {"sentences": sentences}
    entity = validation.entity_accuracy_problems(draft, source_text, title, str(spec.get("topic") or title))
    arc = validation.single_arc_problems(draft, source_text, title, str(spec.get("topic") or title))
    return entity, arc


def run_all(spec_path: Path | None = None, timing_path: Path | None = None) -> tuple[bool, dict[str, tuple[bool, list]]]:
    spec, film = _load_spec(spec_path)
    words, captions = _load_words_and_captions(timing_path)
    entity_ok, entity_failures = check_entity_accuracy()
    arc_ok, arc_failures = check_single_arc()
    actual_entity, actual_arc = _check_actual_script(spec, film)
    if actual_entity:
        entity_ok = False
        entity_failures = [*entity_failures, {"kind": "actual-script", "problems": actual_entity}]
    if actual_arc:
        arc_ok = False
        arc_failures = [*arc_failures, {"kind": "actual-script", "problems": actual_arc}]
    results = {
        "HEADER_RESET": check_header_reset(film),
        "TOKEN_ATOMICITY": check_token_atomicity(words, captions),
        "SAFE_BOUNDS": check_safe_bounds(film, captions),
        "ENTITY_ACCURACY": (entity_ok, entity_failures),
        "SINGLE_ARC": (arc_ok, arc_failures),
    }
    return all(ok for ok, _ in results.values()), results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", type=Path, default=None)
    parser.add_argument("--timing", type=Path, default=None)
    args = parser.parse_args()
    ok, results = run_all(args.spec, args.timing)
    for name in ("HEADER_RESET", "TOKEN_ATOMICITY", "SAFE_BOUNDS", "ENTITY_ACCURACY", "SINGLE_ARC"):
        passed, failures = results[name]
        print(f"{name}={'PASS' if passed else 'FAIL'}")
        if not passed:
            print(f"{name}_DETAIL=" + json.dumps(failures[:4], ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
