"""Narrate the film with one consistent Qwen3-TTS voice.

The script keeps one speaker, one model load and one delivery profile for the
whole film.  It splits the narration into natural scene/sentence breath groups,
generates them with the same settings, and joins them with smooth fades and
measured pauses instead of clipping or hard cuts.  Pacing, pause length and a
little sampling variation come from the script's own tone.
"""
import hashlib
import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

MODEL_ID = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
SPEAKER = "Ryan"
LANGUAGE = "English"

TARGET_RMS_DB = -23.0       # speech body level before the final mix
PEAK_CEILING = 0.84         # about -1.5 dBFS, so no chunk ever clips
LEAD_SILENCE = 0.04       # start speaking almost at frame 0
TAIL_SILENCE = 0.06       # no long dead hold after the last word
MIN_GAP = 0.05
MAX_GAP = 0.30            # tight cuts keep visual energy high
MAX_CHUNK_WORDS = 24

PROFILES = {
    "reflective": {
        "label": "calm and reflective",
        "temperature": 0.68,
        "top_p": 0.90,
        "top_k": 40,
        "repetition_penalty": 1.05,
        "sentence_gap": 0.14,
        "scene_gap": 0.22,
        "rate": 0.99,
    },
    "balanced": {
        "label": "measured and warm",
        "temperature": 0.76,
        "top_p": 0.92,
        "top_k": 45,
        "repetition_penalty": 1.05,
        "sentence_gap": 0.12,
        "scene_gap": 0.20,
        "rate": 1.02,
    },
    "vivid": {
        "label": "lively and vivid",
        "temperature": 0.84,
        "top_p": 0.94,
        "top_k": 50,
        "repetition_penalty": 1.05,
        "sentence_gap": 0.09,
        "scene_gap": 0.16,
        "rate": 1.05,
    },
}


def clamp(value, low, high):
    return max(low, min(high, value))


def split_sentences(text):
    text = text.strip()
    pattern = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"“\'(\[])')
    sentences, start = [], 0
    for match in pattern.finditer(text):
        part = text[start:match.start()].strip()
        if part:
            sentences.append(part)
        start = match.end()
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences or ([text] if text else [])


def scene_boundaries(text, sentences):
    """Sentence indices that end a scene from film-spec.json's scene_plan."""
    spec_path = Path("film-spec.json")
    if not spec_path.exists():
        return set()
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return set()
    scenes = (spec.get("scene_plan") or {}).get("scenes") or []
    excerpts = [s.get("narration_excerpt", "") for s in scenes if isinstance(s, dict)]
    if not excerpts or not sentences:
        return set()
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()
    flat = norm(text)
    ends, total = [], 0
    for sentence in sentences:
        total += len(norm(sentence)) + (1 if total else 0)
        ends.append(total)
    boundaries, cursor = set(), 0
    for excerpt in excerpts:
        phrase = norm(excerpt)
        if not phrase:
            continue
        found = flat.find(phrase, cursor)
        if found < 0:
            continue
        cursor = found + len(phrase)
        for index, end in enumerate(ends):
            if end >= cursor:
                boundaries.add(index)
                break
    return boundaries


def paragraph_breaks(text, sentences):
    """True for sentence index i when the next sentence starts a new paragraph."""
    breaks = set()
    positions = []
    cursor = 0
    for sentence in sentences:
        found = text.find(sentence, cursor)
        if found < 0:
            found = cursor
        positions.append((found, found + len(sentence)))
        cursor = found + len(sentence)
    for i in range(len(positions) - 1):
        between = text[positions[i][1]:positions[i + 1][0]]
        if "\n" in between:
            breaks.add(i)
    return breaks


def split_long_sentence(sentence, max_words=MAX_CHUNK_WORDS):
    if len(sentence.split()) <= max_words:
        return [sentence]
    parts = re.split(r"(?<=[,;:])\s+", sentence)
    if len(parts) == 1:
        parts = re.split(r"\s+[—–-]\s+", sentence)
    chunks, current = [], []
    for part in parts:
        words = part.split()
        if current and len(current) + len(words) > max_words:
            chunks.append(" ".join(current))
            current = []
        current.extend(words)
        if len(current) >= max_words:
            chunks.append(" ".join(current))
            current = []
    if current:
        chunks.append(" ".join(current))
    return chunks or [sentence]


def build_chunks(text):
    sentences = split_sentences(text)
    if not sentences:
        raise RuntimeError("narration.txt is empty")
    scene_ends = scene_boundaries(text, sentences)
    para_ends = paragraph_breaks(text, sentences)
    chunks, current, current_words = [], [], 0
    for i, sentence in enumerate(sentences):
        parts = split_long_sentence(sentence)
        for p_index, part in enumerate(parts):
            words = len(part.split())
            if current and current_words + words > MAX_CHUNK_WORDS:
                chunks.append({"text": " ".join(current), "kind": "sentence"})
                current, current_words = [], 0
            current.append(part)
            current_words += words
            if p_index < len(parts) - 1:
                continue
            kind = None
            if i in scene_ends or i in para_ends:
                kind = "scene"
            elif (current_words >= MAX_CHUNK_WORDS or
                  (i + 1 < len(sentences) and
                   current_words + len(sentences[i + 1].split()) > MAX_CHUNK_WORDS)):
                kind = "sentence"
            if kind:
                chunks.append({"text": " ".join(current), "kind": kind})
                current, current_words = [], 0
    if current:
        chunks.append({"text": " ".join(current), "kind": "sentence"})
    if not chunks:
        raise RuntimeError("No narration chunks were created")
    for chunk in chunks:
        chunk["text"] = chunk["text"].strip()
        if chunk["text"] and chunk["text"][-1] not in ".!?…":
            chunk["text"] += "."
    chunks[-1]["kind"] = "end"
    return sentences, chunks


def analyze_tone(text, sentences):
    words = re.findall(r"[A-Za-z0-9'-]+", text)
    count = len(words)
    sentence_count = max(1, len(sentences))
    average = count / sentence_count
    questions = text.count("?")
    exclaims = text.count("!")
    dashes = len(re.findall(r"—|--", text))
    contrasts = re.findall(
        r"\b(?:yet|but|however|although|though|instead|still|extraordinary|remarkable|"
        r"strange|unknown|hidden|vanished|discovered|dramatic|suddenly)\b",
        text,
        re.IGNORECASE,
    )
    short_ratio = sum(1 for s in sentences if len(s.split()) <= 7) / sentence_count
    energy = 0.5
    energy += clamp((average - 14) / 12, -0.4, 0.4) * 0.6
    energy += clamp(len(contrasts) / 4, 0, 1) * 0.14
    energy += clamp((questions + exclaims * 2) / 4, 0, 1) * 0.10
    energy += clamp((short_ratio - 0.15) * 0.5, 0, 0.12)
    energy += clamp(dashes * 0.04, 0, 0.08)
    if questions == 0 and exclaims == 0:
        energy -= clamp((16 - average) / 10, 0, 1) * 0.12
    energy = clamp(energy, 0.0, 1.0)
    if energy < 0.44:
        profile = "reflective"
    elif energy > 0.66:
        profile = "vivid"
    else:
        profile = "balanced"
    return profile, energy


def pause_after(chunk, index, chunks, config):
    if index >= len(chunks) - 1:
        return 0.0
    kind = chunk.get("kind")
    base = config["scene_gap"] if kind in ("scene", "paragraph") else config["sentence_gap"]
    last_sentence = split_sentences(chunk["text"])[-1].rstrip()
    if last_sentence.endswith("?"):
        base += 0.04
    elif last_sentence.endswith("!"):
        base += 0.06
    if last_sentence.endswith("...") or last_sentence.endswith("…"):
        base += 0.10
    words = len(last_sentence.split())
    if words >= 18:
        base += 0.04
    elif words <= 5:
        base -= 0.03
    # a small deterministic breath variation, always from the text itself
    base += ((sum(ord(c) for c in last_sentence) % 7) - 3) * 0.008
    return round(clamp(base, MIN_GAP, MAX_GAP), 3)


def trim_silence(audio, sample_rate):
    if audio.size == 0:
        return audio
    audio = audio - float(np.mean(audio))
    frame = max(1, int(sample_rate * 0.01))
    frames = len(audio) // frame
    if frames == 0:
        return audio
    windows = audio[:frames * frame].reshape(frames, frame)
    rms = np.sqrt(np.mean(windows * windows, axis=1))
    threshold = max(0.0025, float(np.max(rms)) * 0.04)
    active = np.where(rms > threshold)[0]
    if active.size == 0:
        return audio
    start = max(0, int(active[0]) * frame - int(sample_rate * 0.008))
    end = min(len(audio), (int(active[-1]) + 1) * frame + int(sample_rate * 0.020))
    return audio[start:end]


def fade_edges(audio, sample_rate, seconds=0.006):
    if audio.size < 4:
        return audio
    count = min(len(audio) // 2, max(1, int(sample_rate * seconds)))
    if count <= 0:
        return audio
    window = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, count, dtype=np.float32))
    audio = audio.copy()
    audio[:count] *= window
    audio[-count:] *= window[::-1]
    return audio


def soft_limit(audio, ceiling=PEAK_CEILING):
    threshold = ceiling * 0.72
    magnitude = np.abs(audio)
    over = magnitude > threshold
    if not np.any(over):
        return audio
    limited = audio.copy()
    excess = (magnitude[over] - threshold) / (ceiling - threshold)
    limited[over] = np.sign(audio[over]) * (
        threshold + (ceiling - threshold) * np.tanh(excess)
    )
    return limited


def prepare_chunk(audio, sample_rate):
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim > 1:
        audio = audio.mean(axis=-1)
    audio = trim_silence(audio, sample_rate)
    audio = fade_edges(audio, sample_rate)
    if audio.size == 0:
        raise RuntimeError("TTS returned an empty chunk")
    rms = float(np.sqrt(np.mean(audio * audio))) + 1e-9
    target_rms = 10 ** (TARGET_RMS_DB / 20.0)
    audio = audio * (target_rms / rms)
    audio = soft_limit(audio)
    peak = float(np.max(np.abs(audio)))
    if peak > PEAK_CEILING:
        audio = audio * (PEAK_CEILING / peak)
    return audio.astype(np.float32)


def join_segments(segments, gaps, sample_rate):
    fade = int(sample_rate * 0.006)
    lead = np.zeros(int(sample_rate * LEAD_SILENCE), dtype=np.float32)
    pieces = [lead, segments[0]]
    for index in range(1, len(segments)):
        gap = max(gaps[index - 1], 0.02)
        # Two short edge fades plus a measured pause: the join is continuous
        # even when the pause is short, so there is no click or hard cut.
        silence = np.zeros(max(0, int((gap - 2 * fade / sample_rate) * sample_rate)),
                           dtype=np.float32)
        pieces.extend([silence, segments[index]])
    pieces.append(np.zeros(int(sample_rate * TAIL_SILENCE), dtype=np.float32))
    return np.concatenate(pieces).astype(np.float32)


def master_audio(raw_path, output_path, sample_rate, rate):
    if not shutil.which("ffmpeg"):
        shutil.copyfile(raw_path, output_path)
        return False
    filters = []
    if abs(rate - 1.0) > 0.004:
        filters.append(f"atempo={rate:.4f}")
    filters.extend([
        "highpass=f=65",
        "equalizer=f=180:t=q:w=1.0:g=1.2",
        "equalizer=f=3000:t=q:w=1.2:g=0.6",
        "acompressor=threshold=-20dB:ratio=2:attack=15:release=180:makeup=2",
        f"alimiter=limit={PEAK_CEILING:.2f}:attack=5:release=80:level=false",
        f"aresample={sample_rate}",
    ])
    command = [
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_path),
        "-af", ",".join(filters), "-ac", "1", "-c:a", "pcm_s16le",
        str(output_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        print("FFMPEG_MASTER_FALLBACK=" + result.stderr.strip()[:300])
        shutil.copyfile(raw_path, output_path)
        return False
    return True


def main():
    torch.set_num_threads(4)
    text = Path("narration.txt").read_text(encoding="utf-8").strip()
    if not text:
        raise RuntimeError("narration.txt is empty")
    sentences, chunks = build_chunks(text)
    profile_name, energy = analyze_tone(text, sentences)
    config = PROFILES[profile_name]
    print(f"TONE_ENERGY={energy:.3f}")
    print(f"TONE_PROFILE={profile_name} ({config['label']})")
    print(f"TONE_TEMPERATURE={config['temperature']}")
    print(f"TONE_RATE={config['rate']}")
    print(f"NARRATION_CHUNKS={len(chunks)}")

    print(f"Loading {MODEL_ID} on CPU")
    started = time.time()
    model = Qwen3TTSModel.from_pretrained(
        MODEL_ID, device_map="cpu", dtype=torch.float32
    )
    print(f"MODEL_LOAD_SECONDS={time.time() - started:.1f}")

    seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16) % (2 ** 31 - 1)
    # The 0.6B CustomVoice model ignores `instruct`; delivery comes from the
    # shared speaker, shared sampling settings, punctuation and the joins.
    started = time.time()
    segments, gaps, sample_rate = [], [], None
    for index, chunk in enumerate(chunks):
        words = len(chunk["text"].split())
        max_new = int(max(256, min(2048, words / 2.0 * 12 * 1.8 + 192)))
        torch.manual_seed(seed + index)
        wavs, sr = model.generate_custom_voice(
            text=chunk["text"],
            language=LANGUAGE,
            speaker=SPEAKER,
            instruct=None,
            do_sample=True,
            top_k=config["top_k"],
            top_p=config["top_p"],
            temperature=config["temperature"],
            repetition_penalty=config["repetition_penalty"],
            max_new_tokens=max_new,
        )
        sample_rate = int(sr) if sample_rate is None else sample_rate
        audio = prepare_chunk(wavs[0], sample_rate)
        gap = pause_after(chunk, index, chunks, config)
        segments.append(audio)
        gaps.append(gap)
        print(
            f"CHUNK {index + 1}/{len(chunks)}: words={words} "
            f"seconds={len(audio) / sample_rate:.2f} gap_after={gap:.2f}"
        )

    joined = join_segments(segments, gaps, sample_rate)
    raw_path = Path("narration-raw.wav")
    sf.write(raw_path, joined, sample_rate, subtype="PCM_16")
    output_path = Path("narration.wav")
    mastered = master_audio(raw_path, output_path, sample_rate, config["rate"])
    raw_path.unlink(missing_ok=True)
    final_audio, final_sr = sf.read(output_path)
    duration = len(final_audio) / final_sr
    peak_dbfs = 20 * math.log10(max(1e-9, float(np.max(np.abs(final_audio)))))
    print(f"GENERATION_SECONDS={time.time() - started:.1f}")
    print(f"MASTERED={'YES' if mastered else 'NO'}")
    print(f"AUDIO_SECONDS={duration:.2f}")
    print(f"SAMPLE_RATE={final_sr}")
    print(f"PEAK_DBFS={peak_dbfs:.2f}")
    print("NARRATION=SUCCESS")


if __name__ == "__main__":
    main()
