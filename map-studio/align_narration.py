import json
from pathlib import Path
import soundfile as sf
import whisper

audio, sr = sf.read("narration.wav")
duration = len(audio) / sr
model = whisper.load_model("tiny.en", device="cpu")
result = model.transcribe(
    "narration.wav", language="en", beam_size=5,
    word_timestamps=True, fp16=False
)
words = []
for segment in result.get("segments", []):
    for word in segment.get("words", []):
        token = word["word"].strip()
        if token:
            words.append({"start": round(max(0, word["start"]), 3),
                          "end": round(min(duration, word["end"]), 3),
                          "word": token})
if not words:
    raise RuntimeError("No timestamped words returned by speech alignment")

captions, group = [], []
for word in words:
    group.append(word)
    terminal = word["word"].endswith((".", "?", "!"))
    if len(group) >= 4 or (len(group) >= 2 and terminal):
        captions.append([group[0]["start"], group[-1]["end"], " ".join(x["word"] for x in group)])
        group = []
if group:
    captions.append([group[0]["start"], group[-1]["end"], " ".join(x["word"] for x in group)])

final_duration = round(duration + 1.2, 3)
spec_path = Path("film-spec.json")
base_duration = 31.0
if spec_path.exists():
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    base_duration = float(spec["film"]["duration"])
if base_duration <= 0:
    raise RuntimeError("Film specification duration must be positive")
scale = final_duration / base_duration

payload = {"duration": final_duration, "audio_seconds": round(duration, 3),
           "base_duration": base_duration, "words": words, "captions": captions}
Path("out").mkdir(exist_ok=True)
Path("out/caption-timing.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
js = """// Generated from word timestamps measured against narration.wav.
(function () {
  const F = window.FILM, factor = %s;
  F.duration = %s;
  F.camera.forEach(k => { k.t *= factor; if (k.hold) k.hold *= factor; });
  F.layers.forEach(L => {
    if (L.in !== undefined) L.in *= factor;
    if (L.out !== undefined) L.out *= factor;
    if (L.dur !== undefined) L.dur *= factor;
    if (L.to) { if (L.to.at !== undefined) L.to.at *= factor; if (L.to.dur !== undefined) L.to.dur *= factor; }
  });
  window.CAPTION_DATA = %s;
})();
""" % (json.dumps(scale), json.dumps(final_duration), json.dumps(captions))
Path("captions.js").write_text(js, encoding="utf-8")
print("ALIGNMENT=SUCCESS")
print("AUDIO_SECONDS=%.3f" % duration)
print("VIDEO_SECONDS=%.3f" % final_duration)
print("WORD_TIMESTAMPS=%d" % len(words))
print("CAPTION_CUES=%d" % len(captions))
