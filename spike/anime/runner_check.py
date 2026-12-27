"""One-off Engine 3 anime animation check for the GitHub runner.

Not part of the app. It renders one real 16-beat Engine 3 video with
Chatterbox-Nano through the full anime path (animeStudio `toon video` +
ffmpeg audio mux), checks the pull-up rig rules, and writes result.json with
wall time, animation time, audio length, frames, beat actions and file size.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
OUT = ROOT / "spike" / "anime" / "out"
OUT.mkdir(parents=True, exist_ok=True)


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage())


capture = Capture()
root_logger = logging.getLogger("syncral")
root_logger.setLevel(logging.INFO)
root_logger.addHandler(capture)
root_logger.addHandler(logging.StreamHandler(sys.stdout))


def _probe(path: Path) -> dict:
    raw = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-print_format", "json",
                          "-show_format", "-show_streams", str(path)],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(raw)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "seconds": round(float(data.get("format", {}).get("duration") or 0), 2),
        "audio_codec": audio.get("codec_name"), "audio_rate": audio.get("sample_rate"),
        "audio_channels": audio.get("channels"),
        "audio_seconds": round(float(audio.get("duration") or 0), 2),
        "video_codec": video.get("codec_name"),
        "video_size": f"{video.get('width')}x{video.get('height')}",
        "fps": video.get("r_frame_rate"),
        "frames_read": int(video.get("nb_read_frames") or 0),
        "video_seconds": round(float(video.get("duration") or 0), 2),
        "bytes": path.stat().st_size,
    }


def _read_metric(name: str) -> str:
    path = Path(f"/tmp/{name}")
    return path.read_text().strip() if path.exists() else ""


def main() -> int:
    from app.engine3 import engine, render as engine3_render, rig, rules, voice

    result: dict = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    os.environ.setdefault("STICK_TTS", "chatterbox")
    os.environ.setdefault("STICK_TTS_MODEL", "nano")
    os.environ.setdefault("STICK_TTS_DEVICE", "cpu")
    script = json.loads((ROOT / "spike" / "anime" / "script.json").read_text())
    video, notes = rules.repair_video(script)
    words = rules.word_count(video["BEATS"])
    problems = rules.check_batch([video], [])
    result["script"] = {
        "beats": len(video["BEATS"]), "words": words, "repair_notes": notes,
        "check_batch_problems": problems,
        "actions": [{"sentence": b["sentence"], "scene": b["scene"], "action": b["action"],
                     "actors": [{"action": a["action"], "label": a["label"]} for a in b["actors"]]}
                    for b in video["BEATS"]],
    }
    # Pull-up rig rules, on the runner code.
    bottom = rig.pullup_pose(rig.ROOT_BOTTOM)
    top = rig.pullup_pose(rig.ROOT_TOP)
    result["pullup_rig"] = {
        "bar_y": rig.BAR_Y, "root_bottom": rig.ROOT_BOTTOM, "root_top": rig.ROOT_TOP,
        "travel": round(rig.ROOT_BOTTOM - rig.ROOT_TOP, 1),
        "bottom_chin_below_bar": not bottom["chin_above_bar"], "bottom_arm_angles": [round(bottom["elbow_angle_l"], 1), round(bottom["elbow_angle_r"], 1)],
        "top_chin_above_bar": top["chin_above_bar"], "top_chin_clearance": round(top["chin_clearance"], 1),
        "top_elbow_angles": [round(top["elbow_angle_l"], 1), round(top["elbow_angle_r"], 1)],
        "top_elbows_below_shoulders": top["elbow_l"][1] > top["shoulder_l"][1] and top["elbow_r"][1] > top["shoulder_r"][1],
        "body_vertical_bottom_and_top": bottom["body_vertical"] and top["body_vertical"],
        "feet_off_ground_bottom_and_top": bottom["feet_above_ground"] and top["feet_above_ground"],
    }
    assert result["pullup_rig"]["top_chin_above_bar"] and result["pullup_rig"]["top_chin_clearance"] >= 30
    assert result["pullup_rig"]["bottom_chin_below_bar"] and result["pullup_rig"]["body_vertical_bottom_and_top"]
    assert result["pullup_rig"]["feet_off_ground_bottom_and_top"] and result["pullup_rig"]["top_elbows_below_shoulders"]

    result["provider"] = voice.provider()
    result["model_setting"] = voice.chatterbox_model()
    result["device"] = voice.chatterbox_device()
    result["install"] = {
        "anime_npm_seconds": _read_metric("anime_install_seconds.txt"),
        "anime_node_modules_mb": _read_metric("anime_node_modules_mb.txt"),
        "anime_node_modules_files": _read_metric("anime_node_modules_files.txt"),
        "voice_check_old_wall_seconds": 84.4,
    }

    out_mp4 = OUT / "three-bars-and-money.mp4"
    t0 = time.monotonic()
    returned = engine3_render.render_video(video, str(out_mp4), seed=3, handle="@syncral")
    wall = round(time.monotonic() - t0, 2)
    stats = dict(engine.LAST_RENDER_STATS)
    probe = _probe(out_mp4) if out_mp4.exists() else {}
    anime_stats = stats.get("anime") or {}
    log_lines = "\n".join(capture.lines)
    result["render"] = {
        "wall_seconds": wall,
        "returned_seconds": round(float(returned), 2),
        "voice": stats.get("voice"),
        "voice_log": next((line for line in capture.lines if "Chatterbox voice" in line or "Kokoro voice" in line), ""),
        "audio_seconds": stats.get("audio_seconds"),
        "beats": stats.get("beats"),
        "captions": stats.get("captions"),
        "path": anime_stats.get("path") or "pillow-fallback",
        "animation_seconds": anime_stats.get("animation_seconds"),
        "mux_and_total_seconds": round(wall - float(anime_stats.get("animation_seconds") or 0), 2),
        "frames_rendered": anime_stats.get("frames"),
        "frames_in_mp4": probe.get("frames_read"),
        "script_actions": anime_stats.get("script_actions"),
        "scene_layers": anime_stats.get("layers"),
        "scene_bytes": anime_stats.get("scene_bytes"),
        "probe": probe,
        "in_64_75_window": 64.0 <= float(probe.get("seconds") or 0) <= 75.0,
        "anime_log": next((line for line in capture.lines if "Engine 3 anime" in line), ""),
        "pillow_fallback_used": "Pillow fallback" in log_lines or anime_stats.get("path") != "anime",
        "warnings": [line for line in capture.lines if "failed" in line.lower() or "not found" in line.lower()],
        "beats_meta": anime_stats.get("beats_meta", []),
    }
    result["ok"] = bool(
        result["render"]["path"] == "anime" and result["render"]["beats"] >= 15
        and result["render"]["in_64_75_window"] and result["render"]["voice"] == "chatterbox"
        and result["render"]["frames_in_mp4"] == result["render"]["frames_rendered"]
        and result["render"]["probe"].get("video_size") == "1080x1920"
    )
    (ROOT / "spike" / "anime" / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
