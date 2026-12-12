import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
raw = os.environ.get("FILM_SPEC_JSON", "").strip()
if not raw:
    print("FILM_SPEC=DEFAULT (using checked-in film.js and narration.txt)")
    raise SystemExit(0)

try:
    spec = json.loads(raw)
except json.JSONDecodeError as exc:
    raise SystemExit(f"Invalid FILM_SPEC_JSON: {exc}")

required = {"topic", "narration"}
missing = required - spec.keys()
if missing:
    raise SystemExit("Film spec missing required fields: " + ", ".join(sorted(missing)))

topic, narration = spec["topic"], spec["narration"]
film, scene_plan = spec.get("film"), spec.get("scene_plan")
if not isinstance(topic, str) or not topic.strip():
    raise SystemExit("topic must be a non-empty string")
if not isinstance(narration, str) or len(narration.split()) < 20:
    raise SystemExit("narration must contain at least 20 words")
if film is None and scene_plan is None:
    raise SystemExit("Provide either scene_plan or film")
if film is not None and not isinstance(film, dict):
    raise SystemExit("film must be a JSON object")
if scene_plan is not None and not isinstance(scene_plan, dict):
    raise SystemExit("scene_plan must be a JSON object")

if film is None:
    duration = float(scene_plan.get("duration", 30))
    film = {
        "size": scene_plan.get("size", [1080, 1920]),
        "fps": int(scene_plan.get("fps", 30)),
        "duration": duration,
        "camera": [{"t": 0, "lon": 0, "lat": 0, "span": 180},
                   {"t": duration, "lon": 0, "lat": 0, "span": 180}],
        "layers": []
    }

duration = film.get("duration")
if not isinstance(duration, (int, float)) or duration <= 0:
    raise SystemExit("film.duration must be positive")
if not isinstance(film.get("size"), list) or len(film["size"]) != 2:
    raise SystemExit("film.size must be [width, height]")
if not isinstance(film.get("camera"), list) or len(film["camera"]) < 2:
    raise SystemExit("film.camera must contain at least two keyframes")
if not isinstance(film.get("layers"), list):
    raise SystemExit("film.layers must be an array")

supported = {"country", "zone", "icon", "label", "title", "ring", "wind",
             "arrow", "pulse", "counter", "grade", "source"}
for i, layer in enumerate(film["layers"]):
    if not isinstance(layer, dict) or layer.get("type") not in supported:
        raise SystemExit(f"film.layers[{i}] has an unsupported or missing type")
    if not isinstance(layer.get("in"), (int, float)):
        raise SystemExit(f"film.layers[{i}].in must be a number")

for i, key in enumerate(film["camera"]):
    if not isinstance(key, dict) or not all(k in key for k in ("t", "lon", "lat", "span")):
        raise SystemExit(f"film.camera[{i}] needs t, lon, lat and span")
    if key["span"] <= 0:
        raise SystemExit(f"film.camera[{i}].span must be positive")

(ROOT / "narration.txt").write_text(narration.strip() + "\n", encoding="utf-8")
(ROOT / "film-spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
(ROOT / "film.js").write_text(
    "// Generated from the validated workflow film specification.\n"
    "window.FILM = " + json.dumps(film, ensure_ascii=False) + ";\n",
    encoding="utf-8",
)
print("FILM_SPEC=VALID")
print("TOPIC=" + topic.strip())
print("NARRATION_WORDS=" + str(len(narration.split())))
print("SCENE_LAYERS=" + str(len(film["layers"])))
