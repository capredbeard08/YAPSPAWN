import json
import re
from pathlib import Path

WORD = re.compile(r"[\\w'-]+", re.UNICODE)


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
        excerpt = scene.get("narration_excerpt", "")
        phrase = tokens(excerpt)
        if not phrase:
            raise ValueError(f"scene_plan.scenes[{index}].narration_excerpt is required")
        found = None
        for start in range(cursor, len(spoken) - len(phrase) + 1):
            if spoken[start:start + len(phrase)] == phrase:
                found = start
                break
        if found is None:
            raise ValueError(
                f"Scene {index + 1} narration_excerpt was not found in order in narration: {excerpt!r}"
            )
        first, last = found, found + len(phrase) - 1
        start_t = duration * first / max(1, len(words))
        end_t = duration * (last + 1) / max(1, len(words))
        cursor = last + 1

        focus = scene.get("focus")
        if not isinstance(focus, dict) or not all(k in focus for k in ("lon", "lat", "span")):
            raise ValueError(f"Scene {index + 1} focus needs lon, lat and span")
        lon, lat, span = float(focus["lon"]), float(focus["lat"]), float(focus["span"])
        if span <= 0:
            raise ValueError(f"Scene {index + 1} focus.span must be positive")
        camera.extend([
            {"t": round(start_t, 3), "lon": lon, "lat": lat, "span": span, "rot": float(focus.get("rot", 0))},
            {"t": round(end_t, 3), "lon": lon, "lat": lat, "span": span, "rot": float(focus.get("rot", 0))}
        ])
        begin, finish = round(start_t, 3), round(end_t, 3)
        country = scene.get("country")
        if country:
            layers.append({"type": "country", "name": country, "color": scene.get("country_color", "#39d353"),
                           "alpha": 0.35, "in": begin, "out": finish})
        if scene.get("title"):
            layers.append({"type": "title", "text": scene["title"], "x": 0.5, "y": 0.25,
                           "size": int(scene.get("title_size", 88)), "in": begin, "out": finish})
        for label in scene.get("labels", []):
            layers.append({"type": "label", "text": label["text"], "lon": float(label["lon"]),
                           "lat": float(label["lat"]), "size": int(label.get("size", 38)),
                           "in": begin, "out": finish})
        for zone in scene.get("zones", []):
            layers.append({"type": "zone", "lon": float(zone["lon"]), "lat": float(zone["lat"]),
                           "rx": float(zone.get("rx", 5)), "ry": float(zone.get("ry", 3)),
                           "color": zone.get("color", "#2f8dff"), "alpha": float(zone.get("alpha", 0.45)),
                           "in": begin, "out": finish})
        for icon in scene.get("icons", []):
            layers.append({"type": "icon", "emoji": icon["emoji"], "lon": float(icon["lon"]),
                           "lat": float(icon["lat"]), "size": int(icon.get("size", 110)),
                           "in": begin, "out": finish})
        for arrow in scene.get("arrows", []):
            layers.append({"type": "arrow", "from": arrow["from"], "dest": arrow["dest"],
                           "bend": float(arrow.get("bend", 0.12)), "color": arrow.get("color", "#e8eef2"),
                           "in": begin, "out": finish})
        if scene.get("source"):
            layers.append({"type": "source", "text": scene["source"], "in": begin, "out": finish})

    # Keep keyframes ordered and ensure the final keyframe reaches the declared film duration.
    camera.sort(key=lambda item: item["t"])
    if not camera:
        raise ValueError("scene_plan did not produce camera keyframes")
    if camera[0]["t"] > 0:
        first = dict(camera[0]); first["t"] = 0
        camera.insert(0, first)
    if camera[-1]["t"] < duration:
        last = dict(camera[-1]); last["t"] = duration
        camera.append(last)

    return {
        "size": plan.get("size", [1080, 1920]),
        "fps": int(plan.get("fps", 30)),
        "duration": duration,
        "camera": camera,
        "layers": layers,
        "captionWords": int(plan.get("captionWords", 4)),
        "captionY": float(plan.get("captionY", 0.71)),
        "captionSize": int(plan.get("captionSize", 50))
    }


def main():
    path = Path("film-spec.json")
    spec = json.loads(path.read_text(encoding="utf-8"))
    generated = build_scene_plan(spec)
    if generated is None:
        print("SCENE_PLAN=SKIPPED (using supplied film timeline)")
        return
    spec["film"] = generated
    path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    js = "// Generated by build_scene_plan.py from narration-linked scene beats.\\n"
    js += "window.FILM = " + json.dumps(generated, ensure_ascii=False) + ";\\n"
    Path("film.js").write_text(js, encoding="utf-8")
    print("SCENE_PLAN=SUCCESS")
    print("SCENES=" + str(len(spec["scene_plan"]["scenes"])))
    print("GENERATED_LAYERS=" + str(len(generated["layers"])))
    print("CAMERA_KEYFRAMES=" + str(len(generated["camera"])))


if __name__ == "__main__":
    main()
