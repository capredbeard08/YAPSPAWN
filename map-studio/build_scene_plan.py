import json
import re
from pathlib import Path

WORD = re.compile(r"[\w'-]+", re.UNICODE)


def tokens(text):
    return [m.group(0).casefold() for m in WORD.finditer(text)]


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

    camera, layers = [], []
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
        camera.append(
            {"t": begin, "lon": lon, "lat": lat, "span": span, "rot": float(focus.get("rot", 0))}
        )

        def add(layer):
            layer["in"], layer["out"] = begin, finish
            layers.append(layer)

        if scene.get("country"):
            add({"type": "country", "name": scene["country"], "color": scene.get("country_color", "#39d353"), "alpha": 0.35})
        if scene.get("title"):
            add({"type": "title", "text": scene["title"], "x": 0.5, "y": 0.25, "size": int(scene.get("title_size", 88))})
        for label in scene.get("labels", []):
            add({"type": "label", "text": label["text"], "lon": float(label["lon"]), "lat": float(label["lat"]), "size": int(label.get("size", 38))})
        for zone in scene.get("zones", []):
            add({"type": "zone", "lon": float(zone["lon"]), "lat": float(zone["lat"]),
                 "rx": float(zone.get("rx", 5)), "ry": float(zone.get("ry", 3)),
                 "color": zone.get("color", "#2f8dff"), "alpha": float(zone.get("alpha", 0.45))})
        for icon in scene.get("icons", []):
            add({"type": "icon", "emoji": icon["emoji"], "lon": float(icon["lon"]), "lat": float(icon["lat"]), "size": int(icon.get("size", 110))})
        for arrow in scene.get("arrows", []):
            add({"type": "arrow", "from": arrow["from"], "dest": arrow["dest"],
                 "bend": float(arrow.get("bend", 0.12)), "color": arrow.get("color", "#e8eef2")})
        if scene.get("source"):
            add({"type": "source", "text": scene["source"]})

    camera.sort(key=lambda item: item["t"])
    if camera[0]["t"] > 0:
        first = dict(camera[0]); first["t"] = 0
        camera.insert(0, first)
    if camera[-1]["t"] < duration:
        last = dict(camera[-1]); last["t"] = duration
        camera.append(last)

    film = {
        "size": plan.get("size", [1080, 1920]),
        "fps": int(plan.get("fps", 30)),
        "duration": duration,
        "camera": camera,
        "layers": layers,
        "captionWords": int(plan.get("captionWords", 4)),
        "captionY": float(plan.get("captionY", 0.71)),
        "captionSize": int(plan.get("captionSize", 50))
    }
    # Optional faint channel watermark drawn on every frame. Off unless the plan asks for it.
    mark = plan.get("watermark")
    if isinstance(mark, dict) and str(mark.get("text", "")).strip():
        position = mark.get("position")
        film["watermark"] = {
            "text": str(mark["text"]).strip()[:40],
            "opacity": min(0.6, max(0.05, float(mark.get("opacity", 0.28)))),
            "position": position if position in ("top-left", "top-right", "bottom-left", "bottom-right", "center") else "top-left",
            "size": int(mark.get("size", 34))
        }
    return film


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
