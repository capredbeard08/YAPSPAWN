import json
import os
import re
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

required = {"topic", "narration", "film"}
missing = required - spec.keys()
if missing:
    raise SystemExit("Film spec missing required fields: " + ", ".join(sorted(missing)))

topic = spec["topic"]
narration = spec["narration"]
film = spec["film"]
if not isinstance(topic, str) or not topic.strip():
    raise SystemExit("topic must be a non-empty string")
if not isinstance(narration, str) or len(narration.split()) < 20:
    raise SystemExit("narration must contain at least 20 words")
if not isinstance(film, dict):
    raise SystemExit("film must be a JSON object")

duration = film.get("duration")
if not isinstance(duration, (int, float)) or duration <= 0:
    raise SystemExit("film.duration must be a positive number")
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

# Fail early on malformed camera keyframes rather than producing a broken render.
for i, key in enumerate(film["camera"]):
    if not isinstance(key, dict) or not all(k in key for k in ("t", "lon", "lat", "span")):
        raise SystemExit(f"film.camera[{i}] needs t, lon, lat and span")
    if key["span"] <= 0:
        raise SystemExit(f"film.camera[{i}].span must be positive")

(ROOT / "narration.txt").write_text(narration.strip() + "\\n", encoding="utf-8")
(ROOT / "film-spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
(ROOT / "film.js").write_text(
    "// Generated from the validated workflow film specification.\\n"
    "window.FILM = " + json.dumps(film, ensure_ascii=False) + ";\\n",
    encoding="utf-8",
)
print("FILM_SPEC=VALID")
print("TOPIC=" + topic.strip())
print("NARRATION_WORDS=" + str(len(narration.split())))
print("SCENE_LAYERS=" + str(len(film["layers"])))
