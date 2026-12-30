import json
import math
import re
from pathlib import Path

WORD = re.compile(r"[\w'-]+", re.UNICODE)
PALETTE = ["#2dd4ff", "#ffb703", "#ff4d6d", "#7dff8a", "#c77dff", "#ff8c42"]
CAPTION_ACCENTS = ["#ffd23f", "#ffb703", "#2dd4ff", "#ff6b6b", "#a7ff5c"]
HIGHLIGHT_STEP = 2.35  # seconds: never leave the map unchanged for 2-3 seconds


def tokens(text):
    return [m.group(0).casefold() for m in WORD.finditer(text)]


def _seed(*parts):
    value = 0
    for part in parts:
        for char in str(part):
            value = (value * 131 + ord(char)) & 0xFFFFFFFF
    return value


def _color(seed, step, palette=None):
    palette = palette or PALETTE
    return palette[(seed + step) % len(palette)]


def build_scene_plan(spec):
    plan = spec.get("scene_plan")
    if not isinstance(plan, dict) or not isinstance(plan.get("scenes"), list) or not plan["scenes"]:
        return None
    narration = spec["narration"]
    words = list(WORD.finditer(narration))
    spoken = [m.group(0).casefold() for m in words]
    duration = float(plan.get("duration", 30))
    if duration <= 0:
        raise ValueError("scene_plan.duration must be positive")
    seed = _seed(spec.get("topic", ""), narration)

    camera, layers, ranges = [], [], []
    cursor = 0
    for index, scene in enumerate(plan["scenes"]):
        if not isinstance(scene, dict):
            raise ValueError(f"scene_plan.scenes[{index}] must be an object")
        phrase = tokens(scene.get("narration_excerpt", ""))
        if not phrase:
            raise ValueError(f"Scene {index + 1} needs narration_excerpt")
        found = next((start for start in range(cursor, len(spoken) - len(phrase) + 1)
                      if spoken[start:start + len(phrase)] == phrase), None)
        if found is None:
            raise ValueError(f"Scene {index + 1} narration_excerpt was not found in order: {scene.get('narration_excerpt')!r}")
        first, last = found, found + len(phrase) - 1
        start_t = duration * first / max(1, len(words))
        end_t = duration * (last + 1) / max(1, len(words))
        cursor = last + 1

        focus = scene.get("focus")
        if not isinstance(focus, dict) or not all(k in focus for k in ("lon", "lat", "span")):
            raise ValueError(f"Scene {index + 1} focus needs lon, lat and span")
        lon, lat, span = float(focus["lon"]), float(focus["lat"]), float(focus["span"])
        if not -180 <= lon <= 180 or not -90 <= lat <= 90 or span <= 0:
            raise ValueError(f"Scene {index + 1} has invalid focus coordinates/span")
        begin, finish = round(start_t, 3), round(end_t, 3)
        # Each upload gets its own small camera tilt and colour order, so two
        # consecutive Shorts never use the same camera/prop template.
        base_rot = float(focus.get("rot", 0)) + (((seed + index * 3) % 5) - 2) * 0.7
        ranges.append({"index": index, "begin": begin, "finish": finish, "lon": lon, "lat": lat,
                       "span": span, "rot": base_rot})

        def add(layer):
            layer["in"], layer["out"] = begin, finish
            layers.append(layer)

        if scene.get("country"):
            add({"type": "country", "name": scene["country"],
                 "color": scene.get("country_color", _color(seed, index + 2)), "alpha": 0.35})
        if scene.get("title"):
            add({"type": "title", "text": scene["title"], "x": 0.5, "y": 0.245,
                 "size": int(scene.get("title_size", 92)), "glow": _color(seed, index)})
        for label in scene.get("labels", []):
            add({"type": "label", "text": label["text"], "lon": float(label["lon"]), "lat": float(label["lat"]),
                 "size": int(label.get("size", 38)), "color": _color(seed, index + 4)})
        for zone in scene.get("zones", []):
            add({"type": "zone", "lon": float(zone["lon"]), "lat": float(zone["lat"]),
                 "rx": float(zone.get("rx", 5)), "ry": float(zone.get("ry", 3)),
                 "color": zone.get("color", "#2f8dff"), "alpha": float(zone.get("alpha", 0.45))})
        for icon in scene.get("icons", []):
            add({"type": "icon", "emoji": icon["emoji"], "lon": float(icon["lon"]), "lat": float(icon["lat"]),
                 "size": int(icon.get("size", 110))})
        for arrow in scene.get("arrows", []):
            add({"type": "arrow", "from": arrow["from"], "dest": arrow["dest"],
                 "bend": float(arrow.get("bend", 0.12)), "color": arrow.get("color", "#e8eef2")})
        if scene.get("source"):
            add({"type": "source", "text": scene["source"]})

        # Visual beat cadence: inject a moving highlight (ring, pulse or soft
        # glow) with a new colour every 2.35s in every scene.  This keeps a
        # visual state change inside the 2 to 3 second window even when the
        # script has no labels, arrows or icons in that scene.
        cycle = ["ring", "pulse", "zone"]
        beat, beat_t = 0, begin
        while beat_t < finish - 0.05:
            kind = cycle[(seed + index + beat) % len(cycle)]
            color = _color(seed, index * 2 + beat + 1)
            angle = (seed % 7) * 0.6 + beat * 2.1 + index * 1.3
            layer = {
                "type": kind,
                "lon": round(lon + span * 0.10 * math.cos(angle), 3),
                "lat": round(lat + span * 0.07 * math.sin(angle), 3),
                "color": color,
                "in": round(beat_t, 3),
                "out": round(min(finish, beat_t + 2.0), 3),
            }
            if kind == "zone":
                layer.update({"rx": round(span * 0.14, 3), "ry": round(span * 0.09, 3), "alpha": 0.30})
            elif kind == "ring":
                layer.update({"r": round(span * 0.075, 3), "width": 4})
            else:
                layer.update({"r": round(span * 0.04, 3), "speed": 0.8})
            layers.append(layer)
            beat += 1
            beat_t += HIGHLIGHT_STEP

    # Camera: fast opening zoom-in during the first two seconds, then a small
    # pan, zoom and tilt change every 2.35 seconds inside each scene.
    def add_camera(t, lon_value, lat_value, span_value, rot_value):
        t = round(max(0.0, min(duration, t)), 3)
        entry = {"t": t, "lon": round(lon_value, 3), "lat": round(lat_value, 3),
                 "span": round(span_value, 3), "rot": round(rot_value, 3)}
        for pos, key in enumerate(camera):
            if abs(key["t"] - t) < 0.01:
                camera[pos] = entry
                return
        camera.append(entry)

    first_scene = ranges[0]
    first_length = max(0.1, first_scene["finish"] - first_scene["begin"])
    open_duration = min(1.65, max(0.7, first_length * 0.35))
    # Frame 1 is already on the story (not a zoomed-out world plate), then
    # the camera pushes in fast during the first 1.65 seconds.
    add_camera(0.0, first_scene["lon"], first_scene["lat"],
               first_scene["span"] * (1.08 if duration > open_duration else 1.0), first_scene["rot"])
    add_camera(open_duration, first_scene["lon"], first_scene["lat"], first_scene["span"] * 0.82, first_scene["rot"])
    for item in ranges:
        begin, finish, index = item["begin"], item["finish"], item["index"]
        if begin > 0:
            add_camera(begin, item["lon"], item["lat"], item["span"], item["rot"])
        length = finish - begin
        if length > 2.6:
            steps = max(2, int(math.ceil(length / HIGHLIGHT_STEP)))
            step_length = length / steps
            for step in range(1, steps):
                t = begin + step * step_length
                if t < open_duration + 0.2:
                    continue
                zoom_sign = 1 if ((seed + index + step) % 2 == 0) else -1
                pan_sign = 1 if ((seed // 3 + index + step) % 2 == 0) else -1
                add_camera(t,
                           item["lon"] + pan_sign * item["span"] * 0.045,
                           item["lat"] + zoom_sign * item["span"] * 0.025,
                           item["span"] * (1.0 - 0.055 * zoom_sign),
                           item["rot"] + pan_sign * 1.4)
    last_scene = ranges[-1]
    add_camera(duration, last_scene["lon"], last_scene["lat"], last_scene["span"], last_scene["rot"])
    camera.sort(key=lambda item: item["t"])

    caption_words = max(2, min(4, int(plan.get("captionWords", 3))))
    caption_y = max(0.58, min(0.72, float(plan.get("captionY", 0.68))))
    caption_size = max(30, min(100, int(plan.get("captionSize", 54))))
    return {
        "size": plan.get("size", [1080, 1920]),
        "fps": int(plan.get("fps", 30)),
        "duration": duration,
        "camera": camera,
        "layers": layers,
        "captionWords": caption_words,
        "captionY": caption_y,
        "captionSize": caption_size,
        "accent": plan.get("accent") or _color(seed, 0),
        "captionAccent": plan.get("captionAccent") or _color(seed, 0, CAPTION_ACCENTS),
    }


def main():
    path = Path("film-spec.json")
    if not path.exists():
        print("SCENE_PLAN=SKIPPED (default checked-in film)")
        return
    spec = json.loads(path.read_text(encoding="utf-8"))
    generated = build_scene_plan(spec)
    if generated is None:
        print("SCENE_PLAN=SKIPPED (using supplied film timeline)")
        return
    spec["film"] = generated
    path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    js = "// Generated by build_scene_plan.py from narration-linked scene beats.\n"
    js += "window.FILM = " + json.dumps(generated, ensure_ascii=False) + ";\n"
    Path("film.js").write_text(js, encoding="utf-8")
    print("SCENE_PLAN=SUCCESS")
    print("SCENES=" + str(len(spec["scene_plan"]["scenes"])))
    print("GENERATED_LAYERS=" + str(len(generated["layers"])))
    print("CAMERA_KEYFRAMES=" + str(len(generated["camera"])))


if __name__ == "__main__":
    main()
