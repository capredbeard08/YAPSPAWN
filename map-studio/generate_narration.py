import os, time
from pathlib import Path
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

torch.set_num_threads(4)
model_id = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
print(f"Loading {model_id} on CPU")
started = time.time()
model = Qwen3TTSModel.from_pretrained(
    model_id, device_map="cpu", dtype=torch.float32
)
print(f"MODEL_LOAD_SECONDS={time.time() - started:.1f}")
text = Path("narration.txt").read_text(encoding="utf-8").strip()
started = time.time()
wavs, sample_rate = model.generate_custom_voice(
    text=text,
    language="English",
    speaker="Ryan",
    instruct=(
        "Measured, grounded natural-history documentary narration. "
        "Clear mature male voice, steady pace, composed authority, "
        "natural pauses, subtle human warmth, no announcer exaggeration."
    ),
)
audio = wavs[0]
sf.write("narration.wav", audio, sample_rate)
print(f"GENERATION_SECONDS={time.time() - started:.1f}")
print(f"AUDIO_SECONDS={len(audio) / sample_rate:.2f}")
print(f"SAMPLE_RATE={sample_rate}")
print("NARRATION=SUCCESS")
