"""Step 3 proof: run one real Engine 3 job through the OpenBone path on the runner.

Not part of the app. It calls the real writer, the real Chatterbox voice, and
the normal Engine 3 render pipeline (ENGINE3_RENDERER=openbone is set only by
the proof workflow / this script, never by the app default).

It renders the same real script and voice twice with OpenBone: once with the
production encoder preset (medium, matching animeStudio) and once with
veryfast. It also renders the same script/voice with animeStudio (medium) as a
same-script baseline when animeStudio is available. It records wall times for
script, voice, picture, mux and the total job, probes the finished MP4s, pulls
a still every 5 seconds plus one still per beat, and writes a contact sheet.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "backend"))

OUT = Path(os.environ.get("STEP3_OUT_DIR", str(ROOT / "step3-openbone-out"))).resolve()
OUT.mkdir(parents=True, exist_ok=True)
STILLS_5S = OUT / "stills-5s"
STILLS_BEATS = OUT / "stills-beats"

NICHE = os.environ.get("E3_NICHE", "money, mindset and psychology")
VIDEO_TYPE = os.environ.get("E3_VIDEO_TYPE", "money truth")
HANDLE = os.environ.get("ENGINE3_HANDLE") or "@syncral"
PRODUCTION_PRESET = "medium"
SEED = 3

FONT_BOLD = ROOT / "backend" / "app" / "engine3" / "anime" / "fonts" / "DejaVuSans-Bold.ttf"
FONT_REG = ROOT / "backend" / "app" / "engine3" / "anime" / "fonts" / "DejaVuSans.ttf"


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:
            pass


CAPTURE = Capture()


def setup_logging():
    root = logging.getLogger("syncral")
    root.setLevel(logging.INFO)
    root.addHandler(CAPTURE)
    root.addHandler(logging.StreamHandler(sys.stdout))


def probe(path: Path) -> dict:
    raw = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(raw)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "seconds": round(float(data.get("format", {}).get("duration") or 0), 2),
        "audio_codec": audio.get("codec_name"),
        "audio_rate": audio.get("sample_rate"),
        "audio_channels": audio.get("channels"),
        "audio_seconds": round(float(audio.get("duration") or 0), 2),
        "video_codec": video.get("codec_name"),
        "video_size": f"{video.get('width')}x{video.get('height')}",
        "fps": video.get("r_frame_rate"),
        "frames_read": int(video.get("nb_read_frames") or 0),
        "video_seconds": round(float(video.get("duration") or 0), 2),
        "bytes": path.stat().st_size,
    }


def extract_still(mp4: Path, t: float, dest: Path) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", str(mp4),
         "-frames:v", "1", str(dest)],
        capture_output=True, text=True,
    )
    return proc.returncode == 0 and dest.exists() and dest.stat().st_size > 1000


def _font(size: int, bold: bool = True):
    path = FONT_BOLD if bold else FONT_REG
    try:
        return ImageFont.truetype(str(path), size)
    except Exception:
        try:
            return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
        except Exception:
            return ImageFont.load_default()


def make_contact_sheet(items: list[tuple[Path, str]], out_path: Path, cols: int = 4,
                       thumb_w: int = 360, thumb_h: int = 640, label_h: int = 38) -> None:
    if not items:
        raise RuntimeError("no stills for contact sheet")
    rows = int(math.ceil(len(items) / cols))
    pad = 12
    cell_w = thumb_w + pad * 2
    cell_h = thumb_h + label_h + pad * 2
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (12, 12, 12))
    draw = ImageDraw.Draw(sheet)
    font = _font(22)
    for i, (path, label) in enumerate(items):
        row, col = divmod(i, cols)
        x = col * cell_w + pad
        y = row * cell_h + pad
        try:
            img = Image.open(path).convert("RGB")
            img = img.resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
            sheet.paste(img, (x, y + label_h))
        except Exception:
            draw.rectangle([x, y + label_h, x + thumb_w, y + label_h + thumb_h], outline=(120, 40, 40), width=3)
        draw.text((x + 4, y + 7), label, fill=(245, 214, 64), font=font)
    sheet.save(out_path)
    print("wrote contact sheet", out_path, sheet.size, "frames", len(items))


def collect_stills(mp4: Path, duration: float, beats_meta: list[dict]) -> dict:
    for d in (STILLS_5S, STILLS_BEATS):
        if d.exists():
            for old in d.glob("*.png"):
                old.unlink()
    STILLS_5S.mkdir(parents=True, exist_ok=True)
    STILLS_BEATS.mkdir(parents=True, exist_ok=True)

    five_times = [i * 5 for i in range(0, int(duration // 5) + 1)]
    if duration - five_times[-1] > 1.5:
        five_times.append(round(duration - 0.5, 2))
    items = []
    for t in five_times:
        dest = STILLS_5S / f"t{int(round(t)):03d}s.png"
        extract_still(mp4, t, dest)
        items.append((dest, f"t={t:.1f}s"))
    make_contact_sheet(items, OUT / "contact-sheet.png")

    beat_items = []
    beat_files = []
    for i, beat in enumerate(beats_meta, 1):
        start = float(beat.get("start") or 0.0)
        end = float(beat.get("end") or duration)
        mid = max(0.05, min(duration - 0.1, (start + end) / 2.0))
        actions = ",".join(beat.get("actions") or []) or "?"
        scene = str(beat.get("scene") or "")
        dest = STILLS_BEATS / f"beat{i:02d}-mid.png"
        extract_still(mp4, mid, dest)
        label = f"B{i:02d} {mid:.1f}s {scene} {actions}"[:44]
        beat_items.append((dest, label))
        beat_files.append(str(dest.relative_to(OUT)))
        interesting = scene in ("two", "vs", "race", "circle_people", "shovels") or any(
            a in ("pullup",) for a in (beat.get("actions") or []))
        if interesting and end - start > 0.6:
            for tag, q in (("q25", 0.25), ("q75", 0.75)):
                tt = max(0.05, min(duration - 0.1, start + (end - start) * q))
                ed = STILLS_BEATS / f"beat{i:02d}-{tag}.png"
                extract_still(mp4, tt, ed)
                beat_files.append(str(ed.relative_to(OUT)))
    make_contact_sheet(beat_items, OUT / "beat-sheet.png")
    return {"five_s_times": five_times, "beat_files": beat_files, "five_s_files": [str(p.relative_to(OUT)) for p, _ in items]}


def stage_data(label: str, preset: str, renderer: str, script_seconds: float, run: dict) -> dict:
    voice = run["voice_seconds"]
    picture = run["picture_seconds"]
    mux = run["mux_seconds"]
    total_render = run["render_seconds"]
    other = None
    if voice is not None and picture is not None and mux is not None:
        other = round(total_render - voice - picture - mux, 2)
    return {
        "label": label,
        "renderer": renderer,
        "preset": preset,
        "script_seconds": script_seconds,
        "voice_seconds": voice,
        "picture_seconds": picture,
        "mux_seconds": mux,
        "other_seconds": other,
        "render_seconds": total_render,
        "job_total_seconds": round(script_seconds + total_render, 2),
    }


def main() -> int:
    setup_logging()
    from app.engine3 import engine, render as engine3_render, rules, writer, voice

    result: dict = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "niche": NICHE,
        "video_type": VIDEO_TYPE,
        "handle": HANDLE,
        "production_preset": PRODUCTION_PRESET,
        "provider": voice.provider(),
        "model_setting": voice.chatterbox_model(),
        "device": voice.chatterbox_device(),
        "engine3_renderer_env": os.environ.get("ENGINE3_RENDERER", ""),
    }

    # 1) Real writer, same call shape as process_engine3_batch.
    print(f"Writing real script: niche={NICHE!r} type={VIDEO_TYPE!r}", flush=True)
    t_script = time.monotonic()
    video, problems = asyncio.run(writer.write_script(NICHE, VIDEO_TYPE, 1, 1, [], []))
    script_seconds = round(time.monotonic() - t_script, 2)
    beats = list(video.get("BEATS") or [])
    words = rules.word_count(beats)
    result["script"] = {
        "seconds": script_seconds,
        "problems": problems,
        "beats": len(beats),
        "words": words,
        "estimated_seconds": round(rules.estimate_seconds(beats), 1),
        "title": video.get("TITLE"),
        "subtitle": video.get("SUBTITLE"),
        "slug": video.get("slug"),
        "type": video.get("TYPE"),
        "actions": [
            {
                "index": i,
                "sentence": b.get("sentence"),
                "scene": b.get("scene"),
                "action": b.get("action"),
                "actors": b.get("actors"),
            }
            for i, b in enumerate(beats)
        ],
        "video": video,
    }
    (OUT / "script.json").write_text(json.dumps(video, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Real script: {len(beats)} beats, {words} words, est {rules.estimate_seconds(beats):.1f}s, "
          f"written in {script_seconds:.2f}s, problems={problems}", flush=True)
    if len(beats) < 15 or len(beats) > 17:
        raise RuntimeError(f"real script has {len(beats)} beats; expected 15-17")

    scene_types = [b.get("scene") for b in beats]
    action_list = []
    for b in beats:
        acts = [a.get("action") for a in (b.get("actors") or []) if isinstance(a, dict)]
        if b.get("action"):
            acts.append(b.get("action"))
        action_list.extend([str(a) for a in acts if a])
    result["coverage"] = {
        "scene_types": sorted(set(str(s) for s in scene_types)),
        "has_pullup": "pullup" in action_list,
        "pullup_beats": [i + 1 for i, b in enumerate(beats) if "pullup" in [
            (a.get("action") if isinstance(a, dict) else "") for a in (b.get("actors") or [])
        ] or b.get("action") == "pullup"],
        "pair_beats": [i + 1 for i, b in enumerate(beats) if b.get("scene") in ("two", "vs", "race")],
        "crowd_beats": [i + 1 for i, b in enumerate(beats) if b.get("scene") in ("circle_people", "shovels")],
    }
    print("Scene coverage:", json.dumps(result["coverage"]), flush=True)

    # Real voice stage timer: wraps the exact function engine.render calls.
    orig_chatterbox = engine._chatterbox_beats
    voice_times: list[float] = []

    def timed_chatterbox(voice_mod, sentences):
        t0 = time.monotonic()
        try:
            return orig_chatterbox(voice_mod, sentences)
        finally:
            voice_times.append(time.monotonic() - t0)

    engine._chatterbox_beats = timed_chatterbox

    runs: dict = {}

    def render_run(label: str, renderer: str, preset: str | None) -> tuple[dict, dict, Path]:
        out = OUT / f"{label}.mp4"
        os.environ["ENGINE3_RENDERER"] = renderer
        if preset:
            os.environ["ENGINE3_OPENBONE_PRESET"] = preset
        voice_times.clear()
        CAPTURE.lines.clear()
        print(f"\n=== Rendering {label}: renderer={renderer} preset={preset} ===", flush=True)
        t0 = time.monotonic()
        returned = engine3_render.render_video(video, str(out), seed=SEED, handle=HANDLE)
        wall = round(time.monotonic() - t0, 2)
        stats = json.loads(json.dumps(engine.LAST_RENDER_STATS))
        voice_seconds = round(sum(voice_times), 2) if voice_times else None
        probe_data = probe(out) if out.exists() else {}
        logs = list(CAPTURE.lines)
        anim = stats.get("openbone") if renderer == "openbone" else stats.get("anime")
        anim = anim or {}
        picture = anim.get("picture_seconds")
        mux = anim.get("mux_seconds")
        if renderer == "anime":
            picture = anim.get("animation_seconds")
            mux = None
        run = {
            "label": label,
            "preset": preset,
            "renderer_requested": renderer,
            "renderer_used": stats.get("renderer"),
            "voice": stats.get("voice"),
            "silent": stats.get("silent"),
            "voice_seconds": voice_seconds,
            "picture_seconds": picture,
            "mux_seconds": mux,
            "render_seconds": wall,
            "returned_seconds": round(float(returned), 2),
            "beats": stats.get("beats"),
            "captions": stats.get("captions"),
            "audio_seconds": stats.get("audio_seconds"),
            "frames_rendered": anim.get("frames"),
            "animation_seconds": anim.get("animation_seconds"),
            "full_seconds": anim.get("full_seconds"),
            "probe": probe_data,
            "in_64_75_window": 64.0 <= float(probe_data.get("seconds") or 0) <= 75.0,
            "warnings": [ln for ln in logs if "failed" in ln.lower() or "falling back" in ln.lower()
                         or "not found" in ln.lower()],
            "voice_log": next((ln for ln in logs if "voice:" in ln or "Chatterbox voice" in ln), ""),
            "render_log": next((ln for ln in logs if "Engine 3 " in ln), ""),
            "stats": stats,
            "log_tail": logs[-20:],
        }
        runs[label] = run
        for line in logs:
            print(line, flush=True)
        print(f"{label}: wall={wall}s voice={voice_seconds}s picture={picture}s mux={mux}s "
              f"duration={probe_data.get('seconds')}s frames={probe_data.get('frames_read')} "
              f"path={stats.get('renderer')} voice_used={stats.get('voice')}", flush=True)
        return run, stats, out

    # 2) OpenBone at production preset (medium) and veryfast.
    ob_medium, _, ob_medium_mp4 = render_run("openbone-medium", "openbone", PRODUCTION_PRESET)
    ob_veryfast, _, ob_veryfast_mp4 = render_run("openbone-veryfast", "openbone", "veryfast")

    for run, mp4 in ((ob_medium, ob_medium_mp4), (ob_veryfast, ob_veryfast_mp4)):
        if run["renderer_used"] != "openbone":
            raise RuntimeError(f"{run['label']} did not use OpenBone (used {run['renderer_used']}); logs={run['log_tail']}")
        if run["voice"] != "chatterbox":
            raise RuntimeError(f"{run['label']} voice was {run['voice']!r}, expected chatterbox; logs={run['log_tail']}")
        if not run["probe"].get("seconds"):
            raise RuntimeError(f"{run['label']} produced no readable mp4: {mp4}")
        if not run["in_64_75_window"]:
            raise RuntimeError(f"{run['label']} is {run['probe'].get('seconds')}s; expected 64-75s")
        if run["beats"] != len(beats):
            raise RuntimeError(f"{run['label']} rendered {run['beats']} beats, expected {len(beats)}")
        if run["probe"].get("video_size") != "1080x1920":
            raise RuntimeError(f"{run['label']} video size {run['probe'].get('video_size')} != 1080x1920")
        if run["probe"].get("audio_codec") != "aac":
            raise RuntimeError(f"{run['label']} audio codec {run['probe'].get('audio_codec')} != aac")
        if run["probe"].get("audio_rate") != "44100":
            raise RuntimeError(f"{run['label']} audio rate {run['probe'].get('audio_rate')} != 44100")

    # 3) animeStudio medium on the same real script/voice, when available.
    anime_medium = None
    anime_error = None
    try:
        anime_medium, _, _ = render_run("anime-medium", "anime", None)
        if anime_medium["renderer_used"] != "anime":
            anime_error = f"animeStudio did not run (used {anime_medium['renderer_used']})"
    except Exception as exc:
        anime_error = f"{type(exc).__name__}: {exc}"
        print("animeStudio comparison failed:", anime_error, flush=True)

    result["runs"] = runs
    result["anime_comparison_error"] = anime_error
    result["table"] = {
        "openbone_medium": stage_data("openbone_medium", PRODUCTION_PRESET, "openbone", script_seconds, ob_medium),
        "openbone_veryfast": stage_data("openbone_veryfast", "veryfast", "openbone", script_seconds, ob_veryfast),
    }
    if anime_medium is not None and anime_medium["renderer_used"] == "anime":
        anime_row = stage_data("anime_medium", PRODUCTION_PRESET, "anime", script_seconds, anime_medium)
        anime_row["mux_note"] = "anime.py muxes inside the render wall but does not time it separately; mux is in other_seconds"
        result["table"]["anime_medium"] = anime_row
        result["table"]["anime_medium"]["mux_and_overhead_seconds"] = round(
            float(anime_medium["render_seconds"]) - float(anime_medium["voice_seconds"] or 0)
            - float(anime_medium["picture_seconds"] or 0), 2)

    # 4) Finished-video stills: production OpenBone run (medium).
    duration = float(ob_medium["probe"]["seconds"])
    beats_meta = (ob_medium["stats"].get("openbone") or {}).get("beats_meta") or []
    result["stills"] = collect_stills(ob_medium_mp4, duration, [
        {**b, "scene": (beats[i].get("scene") if i < len(beats) else "")}
        for i, b in enumerate(beats_meta)
    ])

    compact = {k: v for k, v in result.items() if k not in ("runs", "stills")}
    compact["runs"] = {
        name: {k: v for k, v in run.items() if k not in ("stats", "log_tail")}
        for name, run in runs.items()
    }
    (OUT / "timings.json").write_text(json.dumps(compact, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== STEP 3 TIMING TABLE ===", flush=True)
    print(json.dumps(result["table"], indent=2), flush=True)
    print("Output directory:", OUT, flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "error.json").write_text(json.dumps({
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }, indent=2), encoding="utf-8")
        raise
