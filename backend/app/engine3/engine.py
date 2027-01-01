"""Stick-figure-on-black explainer renderer (9:16, 1080x1920, 30 fps).

Ported from the owner's "stick video studio" skill engine.py.
Draws every frame in Python (Pillow), adds a voiceover and a soft pad, and encodes with ffmpeg.

Voice, chosen by STICK_TTS (default chatterbox):
  1. chatterbox - Chatterbox-Nano 110M on CPU, 24 kHz, with a fixed neutral
     reference clip. Inline emotion tags ([sigh], [chuckle], [laugh]) stay in the
     speech text and are removed from captions and subtitles.
  2. kokoro - Kokoro-82M (voice.voice_name(), default am_michael, CPU, 24 kHz).
  3. piper - Piper en_US-ryan-high (STICK_VOICE env var, or the .onnx voice in
     STICK_VOICE_DIR, ./voices, /opt/voices, /data/voices, /tmp/syncral-voices).

Chatterbox and Kokoro are tried first when selected; if the model is missing or
fails on any beat, the renderer logs it and falls back to Piper, so a batch never
dies. Piper is also used when STICK_TTS=piper. If no Piper voice exists at all,
SILENT mode estimates timing from word count and writes .voiceover.txt and .srt.

The real audio length of every beat drives the animation timing and the .srt.
Audio is never sped up or stretched to fit the 64-75 second window; the script
words are changed when that is needed.

Due to the numpy/Pillow imports this module is only loaded inside the media worker.
"""
import sys, os, math, json, subprocess, wave, glob, shutil, importlib.util, urllib.request, logging
import numpy as np

logger = logging.getLogger("syncral.engine3")
LAST_RENDER_STATS = {}
from PIL import Image, ImageDraw, ImageFont
from .colors import color_rgb

W, H, FPS = 1080, 1920, 30
WHITE = (245, 245, 245); GREY = (150, 150, 150); YEL = (255, 214, 64)
HERE = os.path.dirname(os.path.abspath(__file__))

VOICE_NAME = "en_US-ryan-high"
VOICE_BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/high/"


# ---------- fonts (Inter if present, else DejaVu / Liberation, else Pillow default) ----------
def _find(cands):
    for c in cands:
        hits = glob.glob(c)
        if hits: return hits[0]
    return None
FB = _find(["/usr/share/fonts/opentype/inter/Inter-Black.otf", "/usr/share/fonts/**/Inter-Black.*", os.path.join(HERE, "../fonts/*Black*"),
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/**/LiberationSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf"])
FBOLD = _find(["/usr/share/fonts/opentype/inter/Inter-Bold.otf", os.path.join(HERE, "../fonts/*Bold*")]) or FB
FMED = _find(["/usr/share/fonts/opentype/inter/Inter-Medium.otf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/**/LiberationSans-Regular.ttf"]) or FBOLD
_fonts = {}
def font(path, size):
    k = (path, size)
    if k not in _fonts:
        try: _fonts[k] = ImageFont.truetype(path, size) if path else ImageFont.load_default(size)
        except Exception: _fonts[k] = ImageFont.load_default(size)
    return _fonts[k]


def _voice_dirs():
    dirs = []
    for d in (os.environ.get("STICK_VOICE_DIR"), "./voices", os.path.join(HERE, "voices"),
              "/opt/voices", "/data/voices", os.path.expanduser("~/voices"), "/tmp/syncral-voices"):
        if d and d not in dirs:
            dirs.append(d)
    return dirs


def find_voice():
    v = os.environ.get("STICK_VOICE")
    if v and os.path.exists(v): return v
    for d in _voice_dirs():
        hits = sorted(glob.glob(os.path.join(d, "*.onnx")))
        if hits: return hits[0]
    return None


VOICE = find_voice()


def ensure_voice(download=True):
    """Return the path of a Piper voice, downloading en_US-ryan-high on first use."""
    global VOICE
    found = find_voice()
    if found:
        VOICE = found
        return found
    if not download:
        return None
    target_dir = os.environ.get("STICK_VOICE_DIR") or "/tmp/syncral-voices"
    try:
        os.makedirs(target_dir, exist_ok=True)
        onnx = os.path.join(target_dir, VOICE_NAME + ".onnx")
        cfg = onnx + ".json"
        for url, dest in ((VOICE_BASE_URL + VOICE_NAME + ".onnx", onnx),
                          (VOICE_BASE_URL + VOICE_NAME + ".onnx.json", cfg)):
            if not os.path.exists(dest) or os.path.getsize(dest) == 0:
                tmp = dest + ".part"
                with urllib.request.urlopen(url, timeout=120) as src, open(tmp, "wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 256)
                os.replace(tmp, dest)
        if os.path.exists(onnx):
            VOICE = onnx
            return onnx
    except Exception:
        return None
    return None


GAP = 0.75          # pause between sentences (s)
WPS_SILENT = 2.5    # words per second used to time beats when there is no voice
MIN_TIKTOK = 61.0   # TikTok Creator Rewards only pays on videos of 1 minute or more
TARGET_MIN, TARGET_MAX = 64.0, 75.0

def clamp(x): return max(0.0, min(1.0, x))
def ease(x): x = clamp(x); return 1 - (1 - x) ** 3

# ---------- primitives (all take local time t) ----------
def line(d, t, x1, y1, x2, y2, t0, dur=0.4, w=6, col=WHITE):
    k = ease((t - t0) / dur)
    if k <= 0: return
    col = color_rgb(col, WHITE)
    d.line([(x1, y1), (x1 + (x2 - x1) * k, y1 + (y2 - y1) * k)], fill=col, width=w)
    if w >= 5:
        r = w / 2
        d.ellipse([x1 - r, y1 - r, x1 + r, y1 + r], fill=col)
        ex, ey = x1 + (x2 - x1) * k, y1 + (y2 - y1) * k
        d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=col)

def circle(d, t, cx, cy, r, t0, dur=0.4, w=6, col=WHITE, fill=None):
    k = ease((t - t0) / dur)
    if k <= 0: return
    col = color_rgb(col, WHITE)
    if fill is not None:
        fill = color_rgb(fill, WHITE)
    if fill is not None and k >= 1: d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)
    d.arc([cx - r, cy - r, cx + r, cy + r], -90, -90 + 360 * k, fill=col, width=w)

def rect(d, t, x1, y1, x2, y2, t0, dur=0.6, w=6, col=WHITE):
    col = color_rgb(col, WHITE)
    pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]
    seg = dur / 4
    for i in range(4):
        line(d, t, *pts[i], *pts[i + 1], t0 + i * seg, seg, w, col)

def text(d, t, x, y, s, size, t0, col=WHITE, f=None, anchor="mm", pop=True):
    f = f or FBOLD
    k = clamp((t - t0) / 0.25)
    if k <= 0: return
    col = color_rgb(col, WHITE)
    sz = int(size * (0.7 + 0.3 * ease(k))) if pop else size
    d.text((x, y), s, font=font(f, max(8, sz)), fill=col, anchor=anchor)

def counter(d, t, x, y, v0, v1, t0, dur, size, fmt="${:,.0f}", col=WHITE):
    if t < t0: return
    col = color_rgb(col, WHITE)
    v = v0 + (v1 - v0) * ease((t - t0) / dur)
    d.text((x, y), fmt.format(v), font=font(FB, size), fill=col, anchor="mm")

def tag(d, t, x, y, s, t0, size=34, col=WHITE):
    if t < t0: return
    col = color_rgb(col, WHITE)
    f = font(FBOLD, size)
    bw = d.textlength(s, font=f) + 36; bh = size + 26
    k = ease((t - t0) / 0.3)
    d.rounded_rectangle([x - bw / 2, y - bh / 2, x + bw / 2, y + bh / 2], radius=12, outline=col, width=5)
    if k > 0.5: d.text((x, y), s, font=f, fill=col, anchor="mm")

def arrow(d, t, x1, y1, x2, y2, t0, dur=0.4, w=6, col=WHITE):
    col = color_rgb(col, WHITE)
    line(d, t, x1, y1, x2, y2, t0, dur, w, col)
    if t >= t0 + dur:
        a = math.atan2(y2 - y1, x2 - x1)
        for s in (2.6, -2.6):
            d.line([(x2, y2), (x2 + 26 * math.cos(a + s), y2 + 26 * math.sin(a + s))], fill=col, width=w)

def fig(d, t, x, y, t0, s=1.0, la=25, ra=25, ll=14, rl=14, walk=False, bounce=False, dur=0.8, w=7, col=WHITE):
    """Stick figure standing on (x, y). la/ra/ll/rl = degrees out from straight down. >90 raises the arm (150 = up)."""
    col = color_rgb(col, WHITE)
    if walk and t > t0 + dur:
        sw = 22 * math.sin((t - t0) * 7)
        ll, rl = 14 + sw, 14 - sw
    if bounce and t > t0 + dur:
        y = y - abs(math.sin((t - t0) * 5)) * 18 * s
    hy = y - 175 * s; sh = y - 128 * s; hip = y - 62 * s
    seg = dur / 6
    circle(d, t, x, hy, 30 * s, t0, seg * 1.5, w, col)
    line(d, t, x, hy + 30 * s, x, hip, t0 + seg, seg, w, col)
    def limb(oy, ang, side, ln, tt):
        a = math.radians(ang)
        line(d, t, x, oy, x + side * ln * math.sin(a), oy + ln * math.cos(a), tt, seg, w, col)
    limb(sh, la, -1, 72 * s, t0 + seg * 2)
    limb(sh, ra, 1, 72 * s, t0 + seg * 3)
    limb(hip, ll, -1, 80 * s, t0 + seg * 4)
    limb(hip, rl, 1, 80 * s, t0 + seg * 5)
    return (x + 72 * s * math.sin(math.radians(ra)), sh + 72 * s * math.cos(math.radians(ra)))

def ground(d, t, t0, y=1330, x1=120, x2=960):
    col = color_rgb(GREY, WHITE)
    line(d, t, x1, y, x2, y, t0, 0.5, 5, GREY)

# ---------- audio ----------
SR = 22050
def tts(textline, path, length_scale=1.2):
    """Piper TTS for one sentence (fallback voice). Returns (seconds, sample_rate)."""
    subprocess.run([sys.executable, "-m", "piper", "-m", VOICE, "-f", path, "--length_scale", str(length_scale), "--sentence_silence", "0"],
                   input=textline.encode(), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with wave.open(path) as wf:
        return wf.getnframes() / wf.getframerate(), wf.getframerate()


def _chatterbox_beats(voice_mod, sentences):
    """Speak all beats with Chatterbox in natural order, sentence by sentence.

    No speed change and no retries: each beat is spoken as written, then joined
    with a natural pause (slightly longer at a beat change). Returns
    (arrays, pauses, sample_rate) or None when Chatterbox fails, so the caller
    can use the Piper fallback.
    """
    pauses = [voice_mod.pause_after(s, beat_change=True) for s in sentences]
    arrays = []
    try:
        for sent in sentences:
            audio, sr = voice_mod.chatterbox_tts(sent)
            arrays.append(audio)
    except Exception as exc:
        logger.warning("Chatterbox voice failed (%s: %s); falling back to Piper", type(exc).__name__, exc)
        return None
    total = voice_mod.total_seconds([len(a) / sr for a in arrays], sentences)
    logger.info(
        "Chatterbox voice: model=%s exaggeration=%.2f total=%.1fs (%s)",
        voice_mod.chatterbox_model(), voice_mod.chatterbox_exaggeration(), total,
        "in 64-75s window" if voice_mod.in_window(total) else "OUTSIDE 64-75s window; change script words, not audio speed",
    )
    return arrays, pauses, sr


def _kokoro_beats(voice_mod, sentences):
    """Speak all beats with Kokoro at its natural pace, sentence by sentence.

    Returns (arrays, pauses, sample_rate) or None when Kokoro fails, so the
    caller can use the Piper fallback. No speed change is applied.
    """
    pauses = [voice_mod.pause_after(s, beat_change=True) for s in sentences]
    arrays = []
    try:
        for sent in sentences:
            audio, sr = voice_mod.kokoro_tts(sent)
            arrays.append(audio)
    except Exception as exc:
        logger.warning("Kokoro voice failed (%s: %s); falling back to Piper", type(exc).__name__, exc)
        return None
    total = voice_mod.total_seconds([len(a) / sr for a in arrays], sentences)
    logger.info("Kokoro voice: total=%.1fs", total)
    return arrays, pauses, sr

def pad_music(dur, sr, seed=0):
    """Very quiet ambient chord pad. seed shifts the chord loop so videos don't all sound identical."""
    t = np.arange(int(dur * sr)) / sr
    loops = [[[110, 164.8, 220, 277.2], [98, 146.8, 196, 246.9], [87.3, 130.8, 174.6, 220], [98, 146.8, 196, 246.9]],
             [[130.8, 196, 261.6, 329.6], [110, 164.8, 220, 261.6], [87.3, 130.8, 174.6, 220], [98, 146.8, 196, 246.9]],
             [[146.8, 220, 293.7, 349.2], [116.5, 174.6, 233.1, 293.7], [130.8, 196, 261.6, 329.6], [110, 164.8, 220, 277.2]]]
    chords = loops[seed % len(loops)]
    out = np.zeros_like(t); seglen = 6.0
    for i, ch in enumerate(chords * int(dur // (seglen * 4) + 2)):
        a = i * seglen
        if a > dur: break
        m = (t >= a) & (t < a + seglen + 1.5)
        env = np.clip((t[m] - a) / 1.5, 0, 1) * np.clip((a + seglen + 1.5 - t[m]) / 1.5, 0, 1)
        for f in ch:
            out[m] += env * (np.sin(2 * np.pi * f * t[m]) + 0.3 * np.sin(2 * np.pi * f * 2 * t[m] + 0.3))
    out /= np.max(np.abs(out)) + 1e-9
    return out * 0.045

def _caption_chunks(beats):
    """Split beats into caption chunks (max 4 words). Inline emotion tags stay in
    the speech but are stripped from captions and subtitles. Chunk times still
    span the full real audio length of the beat."""
    from .voice import strip_tags
    chunks = []
    for (st, du, sent, fn) in beats:
        plain = strip_tags(sent)
        groups, g = [], []
        for wd in plain.split():
            g.append(wd)
            if len(g) >= 4 or wd.endswith((",", ".", "?", "!")): groups.append(g); g = []
        if g: groups.append(g)
        nchar = sum(len(" ".join(x)) for x in groups) or 1; tt = st
        for x in groups:
            gd = du * len(" ".join(x)) / nchar
            chunks.append((tt, tt + gd, " ".join(x))); tt += gd
    return chunks


def _srt_time(x):
    h = int(x // 3600); m = int(x % 3600 // 60); s = x % 60
    return f"{h:02d}:{m:02d}:{int(s):02d},{int(round((s - int(s)) * 1000)):03d}"

# ---------- main ----------
def render(sc, out, seed=0, keep_work=False):
    """sc needs TITLE (list of 1-2 lines), SUBTITLE, BEATS [(sentence, scene_fn)], optional HANDLE.
    Returns the video length in seconds."""
    work = out + ".work"; os.makedirs(work, exist_ok=True)
    sentences = [str(entry[0]) for entry in sc.BEATS]
    arrays = None; pauses = None; sr = SR; lead = 0.6; silent = False; voice_used = "piper"
    # 1) Selected neural voice: chatterbox (default) or kokoro. No speed change.
    provider = os.environ.get("STICK_TTS", "").strip().lower()
    if provider not in ("piper", "kokoro", "chatterbox"):
        provider = "chatterbox"
    voice_mod = None
    if provider in ("chatterbox", "kokoro"):
        try:
            from . import voice as voice_mod
        except Exception:
            voice_mod = None
        if voice_mod is not None:
            fitted = _chatterbox_beats(voice_mod, sentences) if provider == "chatterbox" else _kokoro_beats(voice_mod, sentences)
            if fitted is not None:
                arrays, pauses, sr = fitted
                lead = voice_mod.LEAD_IN
                voice_used = provider
    # 2) Piper fallback (or SILENT when no Piper voice exists).
    if arrays is None:
        silent = VOICE is None
        voice_used = "silent" if silent else "piper"
        if silent:
            sr = SR
            arrays = [np.zeros(int(max(1.6, len(s.split()) / WPS_SILENT) * sr), dtype=np.float32) for s in sentences]
            pauses = [GAP] * len(sentences)
        else:
            arrays = []; pauses = []
            for i, sent in enumerate(sentences):
                p = f"{work}/s{i}.wav"; _dur, sr = tts(sent, p)
                with wave.open(p) as wf:
                    a = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768
                arrays.append(a)
                pauses.append(voice_mod.pause_after(sent) if voice_mod is not None else GAP)
            logger.warning("Used Piper fallback voice for %d beats", len(sentences))
    beats = []; pcm = [np.zeros(int(lead * sr), dtype=np.float32)]; cur = lead
    for i, (entry, a) in enumerate(zip(sc.BEATS, arrays)):
        sent, fn = entry[0], entry[1]
        dur = len(a) / sr
        beats.append((cur, dur, sent, fn)); cur += dur + pauses[i]
        pcm.append(np.asarray(a, dtype=np.float32)); pcm.append(np.zeros(int(pauses[i] * sr), dtype=np.float32))
    # Keep the finished video inside the 64-75 second rule: pad the tail when short.
    tail = max(0.8, TARGET_MIN - cur)
    total = cur + tail
    pcm.append(np.zeros(int(tail * sr), dtype=np.float32))
    voice = np.concatenate(pcm)
    pm = pad_music(len(voice) / sr + 0.1, sr, seed)[: len(voice)]; pm = np.pad(pm, (0, len(voice) - len(pm)))
    mix = np.clip(voice * 0.95 + pm, -1, 1)
    with wave.open(f"{work}/mix.wav", "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes((mix * 32767).astype(np.int16).tobytes())

    chunks = _caption_chunks(beats)

    base = os.path.splitext(out)[0]
    with open(base + ".srt", "w") as f:
        for n, (a, b, s) in enumerate(chunks, 1): f.write(f"{n}\n{_srt_time(a)} --> {_srt_time(b)}\n{s}\n\n")
    if silent:
        with open(base + ".voiceover.txt", "w") as f:
            f.write("Read one line per beat. Timing in the video assumes about 2.5 words a second.\n\n")
            for (st, du, sent, fn) in beats: f.write(f"[{st:5.1f}s] {sent}\n")

    handle = getattr(sc, "HANDLE", "") or ""
    # 3) Animation path. OpenBone is opt-in (ENGINE3_RENDERER=openbone); the
    # default stays animeStudio. Any OpenBone failure falls back to animeStudio,
    # and an animeStudio failure falls back to Pillow, so a batch never dies.
    global LAST_RENDER_STATS
    anim_stats = None
    openbone_stats = None
    renderer = os.environ.get("ENGINE3_RENDERER", "anime").strip().lower()
    timed = []
    for i, (st, du, sent, fn) in enumerate(beats):
        entry = sc.BEATS[i]
        meta = entry[2] if len(entry) > 2 and isinstance(entry[2], dict) else {}
        end = beats[i + 1][0] if i + 1 < len(beats) else total
        timed.append({"sentence": sent, "start": st, "end": end, "scene": meta.get("scene"),
                      "args": meta.get("args") or {}, "action": meta.get("action"), "actors": meta.get("actors")})
    try:
        workers = int(os.environ.get("ENGINE3_ANIME_WORKERS", "4") or 4)
    except ValueError:
        workers = 4
    if renderer == "openbone":
        try:
            from . import openbone_bridge
            openbone_stats = openbone_bridge.render_animation(
                timed_beats=timed, chunks=chunks, total=total, title=sc.TITLE, subtitle=sc.SUBTITLE,
                handle=handle, work=work, out_path=out, mix_path=os.path.join(work, "mix.wav"),
                ffmpeg=os.environ.get("FFMPEG_BIN", "ffmpeg"), workers=workers,
            )
            anim_stats = openbone_stats
        except Exception as exc:
            anim_stats = None
            logger.warning("Engine 3 OpenBone path failed (%s: %s); falling back to animeStudio", type(exc).__name__, exc)
    if anim_stats is None and renderer not in ("pillow", "old", "0", "false", "no"):
        try:
            from . import anime
            anim_stats = anime.render_animation(
                timed_beats=timed, chunks=chunks, total=total, title=sc.TITLE, subtitle=sc.SUBTITLE,
                handle=handle, work=work, out_path=out, mix_path=os.path.join(work, "mix.wav"),
                ffmpeg=os.environ.get("FFMPEG_BIN", "ffmpeg"), workers=workers,
            )
        except Exception as exc:
            anim_stats = None
            logger.warning("Engine 3 anime path failed (%s: %s); using the Pillow renderer", type(exc).__name__, exc)
    LAST_RENDER_STATS = {
        "voice": voice_used, "silent": silent, "beats": len(beats), "total": round(total, 2),
        "audio_seconds": round(len(voice) / sr, 2), "captions": len(chunks), "anime": anim_stats,
        "openbone": openbone_stats,
        "renderer": "openbone" if openbone_stats is not None else ("anime" if anim_stats is not None else "pillow"),
    }
    try:
        with open(base + ".stats.json", "w") as f:
            json.dump(LAST_RENDER_STATS, f)
    except Exception:
        pass
    if anim_stats is not None:
        if not keep_work: shutil.rmtree(work, ignore_errors=True)
        return total
    logger.warning("Engine 3 renderer: Pillow fallback")
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                             "-i", f"{work}/mix.wav", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                             "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", "-shortest", "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    for fi in range(int(total * FPS)):
        t = fi / FPS
        img = Image.new("RGB", (W, H), (0, 0, 0)); d = ImageDraw.Draw(img)
        for j, tl in enumerate(sc.TITLE):
            d.text((W / 2, 190 + j * 104), tl, font=font(FB, 92), fill=WHITE, anchor="mm")
        d.text((W / 2, 190 + len(sc.TITLE) * 104 - 20), sc.SUBTITLE, font=font(FMED, 34), fill=GREY, anchor="mm")
        idx = 0
        for k, b in enumerate(beats):
            if t >= b[0] - 0.05: idx = k
        if t >= beats[0][0] - 0.6:
            st, du, sent, fn = beats[idx]
            fn(d, t - st + 0.05, du)
        for (a, b2, s) in chunks:
            if a <= t < b2 + 0.12:
                f = font(FB, 64); tw = d.textlength(s.upper(), font=f)
                if tw > W - 120: f = font(FB, int(64 * (W - 120) / tw))
                d.text((W / 2, 1600), s.upper(), font=f, fill=YEL, anchor="mm", stroke_width=4, stroke_fill=(0, 0, 0))
                break
        if handle: d.text((W / 2, H - 120), handle, font=font(FMED, 30), fill=(90, 90, 90), anchor="mm")
        proc.stdin.write(img.tobytes())
    proc.stdin.close(); proc.wait()
    if proc.returncode != 0: raise RuntimeError("ffmpeg failed for " + out)
    if not keep_work: shutil.rmtree(work, ignore_errors=True)
    return total

if __name__ == "__main__":
    spec = importlib.util.spec_from_file_location("sc", sys.argv[1]); sc = importlib.util.module_from_spec(spec); spec.loader.exec_module(sc)
    print(round(render(sc, sys.argv[2]), 1), "seconds")
