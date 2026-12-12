import json, math
from pathlib import Path
import soundfile as sf
from faster_whisper import WhisperModel

audio, sr = sf.read("narration.wav")
duration = len(audio) / sr
model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
segments, info = model.transcribe(
    "narration.wav", language="en", beam_size=5,
    word_timestamps=True, vad_filter=False
)
words = []
for segment in segments:
    for word in (segment.words or []):
        token = word.word.strip()
        if token:
            words.append({"start": round(max(0, word.start), 3),
                          "end": round(min(duration, word.end), 3),
                          "word": token})
if not words:
    raise RuntimeError("No timestamped words returned by speech alignment")
# Build readable 3-4 word caption cards directly from word-level audio timestamps.
captions, group = [], []
for word in words:
    group.append(word)
    terminal = word["word"].endswith((".", "?", "!"))
    if len(group) >= 4 or (len(group) >= 2 and terminal):
        captions.append([group[0]["start"], group[-1]["end"], " ".join(x["word"] for x in group)])
        group = []
if group:
    captions.append([group[0]["start"], group[-1]["end"], " ".join(x["word"] for x in group)])
# Keep a little end-card time after the final spoken word; never accelerate narration.
final_duration = round(duration + 1.2, 3)
scale = final_duration / 31.0
payload = {"duration": final_duration, "audio_seconds": round(duration, 3),
           "words": words, "captions": captions}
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
