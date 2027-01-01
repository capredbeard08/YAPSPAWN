"""Step 3 follow-up: real job with a pull-up beat and a crowd beat.

Uses the real Engine 3 writer, real Chatterbox voice and the normal render path
with ENGINE3_RENDERER=openbone set only for this proof. Topic wording asks the
writer for a pull-up beat and a shovels/circle_people crowd beat. It retries the
real writer with stronger topic wording until both scenes are present; it never
edits the script by hand.

It renders OpenBone medium (production), OpenBone veryfast and animeStudio
medium on the same script, records the stage wall times, inspects the exact
production OpenBone plan over every pull-up and crowd frame, and extracts
focus stills, a focus contact sheet and the whole-video contact sheet.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(HERE))

import real_job_proof as base  # reuse probe, stills, contact-sheet and table helpers

OUT = base.OUT
STILLS_BEATS = base.STILLS_BEATS

BASE_NICHE = os.environ.get(
    "E3_NICHE",
    "fitness discipline and money: a construction crew that trains with pull-ups before digging",
)
NICHE_ATTEMPTS = [
    BASE_NICHE + ". Required scenes: one beat MUST use action \"pullup\" (one figure hangs from an overhead bar and pulls its chin above the bar) "
    "and one beat MUST use scene \"shovels\" (a crowd digging with shovels) or scene \"circle_people\" (a circle of people around the main figure). "
    "Use exactly 15 beats and keep the total near 175-180 words.",
    BASE_NICHE + ". The previous try missed a required scene. This script MUST contain one beat with scene \"one\" or \"bars\" and action "
    "\"pullup\" (one figure on an overhead bar), and one beat with scene \"shovels\" (a crowd digging with shovels) or scene "
    "\"circle_people\" (a circle of people). Use exactly 15 beats, 175-180 words.",
    "fitness discipline and money: a construction crew that does pull-ups on an overhead bar before digging with shovels. "
    "This script MUST contain one beat with action \"pullup\" on an overhead bar and one beat with scene \"shovels\" showing a crowd "
    "of diggers (or scene \"circle_people\" showing a circle of people). Use exactly 15 beats, 175-180 words.",
    "a parable about a worker who trains with pull-ups every morning and joins a digging crew with shovels. MUST include one beat "
    "with action \"pullup\" (one figure on an overhead bar) and one beat with scene \"shovels\" or \"circle_people\" (a crowd). "
    "Use exactly 15 beats, 175-180 words.",
    BASE_NICHE + ". Keep it short: exactly 15 beats, 175 words total. MUST include one beat with action \"pullup\" on an overhead bar "
    "and one beat with scene \"shovels\" or \"circle_people\" showing a crowd.",
]
VIDEO_TYPE = os.environ.get("E3_VIDEO_TYPE", "money truth")
HANDLE = base.HANDLE
PRODUCTION_PRESET = base.PRODUCTION_PRESET
SEED = base.SEED


def script_coverage(beats: list[dict]) -> dict:
    scene_types = [b.get("scene") for b in beats]
    action_list = []
    for b in beats:
        acts = [a.get("action") for a in (b.get("actors") or []) if isinstance(a, dict)]
        if b.get("action"):
            acts.append(b.get("action"))
        action_list.extend([str(a) for a in acts if a])
    return {
        "scene_types": sorted(set(str(s) for s in scene_types)),
        "has_pullup": "pullup" in action_list,
        "pullup_beats": [i + 1 for i, b in enumerate(beats) if "pullup" in [
            (a.get("action") if isinstance(a, dict) else "") for a in (b.get("actors") or [])
        ] or b.get("action") == "pullup"],
        "pair_beats": [i + 1 for i, b in enumerate(beats) if b.get("scene") in ("two", "vs", "race")],
        "crowd_beats": [i + 1 for i, b in enumerate(beats) if b.get("scene") in ("circle_people", "shovels")],
    }


def collect_focus_stills(mp4: Path, duration: float, checks: dict) -> dict:
    items = []
    files = []
    for p in checks.get("pullup_beats") or []:
        i = int(p.get("beat") or 0)
        for tag, t in (("bottom", p.get("bottom_time")), ("top", p.get("top_time"))):
            if t is None or t < 0 or t >= duration:
                continue
            dest = STILLS_BEATS / f"beat{i:02d}-pullup-{tag}.png"
            if base.extract_still(mp4, float(t), dest):
                items.append((dest, f"B{i:02d} pull-up {tag} {float(t):.1f}s"))
                files.append(str(dest.relative_to(OUT)))
    for c in checks.get("crowd_beats") or []:
        i = int(c.get("beat") or 0)
        s, e = float(c.get("start") or 0), float(c.get("end") or duration)
        for tag, t in (("mid", (s + e) / 2.0), ("q25", s + (e - s) * 0.25), ("q75", s + (e - s) * 0.75)):
            t = max(0.05, min(duration - 0.1, t))
            dest = STILLS_BEATS / f"beat{i:02d}-crowd-{tag}.png"
            if base.extract_still(mp4, t, dest):
                items.append((dest, f"B{i:02d} crowd {tag} {t:.1f}s"))
                files.append(str(dest.relative_to(OUT)))
    if items:
        base.make_contact_sheet(items, OUT / "pullup-crowd-sheet.png")
    return {"focus_files": files, "focus_sheet": "pullup-crowd-sheet.png" if items else None}


def table_row(label: str, preset: str, renderer: str, script_seconds: float, run: dict) -> dict:
    voice = run["voice_seconds"]
    picture = run["picture_seconds"]
    mux = run["mux_seconds"]
    total_render = run["render_seconds"]
    other = round(total_render - voice - picture - mux, 2) if None not in (voice, picture, mux) else None
    return {
        "label": label, "renderer": renderer, "preset": preset,
        "script_seconds": script_seconds, "voice_seconds": voice,
        "picture_seconds": picture, "mux_seconds": mux, "other_seconds": other,
        "render_seconds": total_render,
        "job_total_seconds": round(script_seconds + total_render, 2),
    }


def main() -> int:
    base.setup_logging()
    from app.engine3 import engine, render as engine3_render, rules, writer, voice, openbone_bridge

    result: dict = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "niche": BASE_NICHE,
        "video_type": VIDEO_TYPE,
        "handle": HANDLE,
        "production_preset": PRODUCTION_PRESET,
        "provider": voice.provider(),
        "model_setting": voice.chatterbox_model(),
        "device": voice.chatterbox_device(),
        "engine3_renderer_env": os.environ.get("ENGINE3_RENDERER", ""),
    }

    # 1) Real writer. Try topic wording until both required scene types land.
    writer_attempts: list[dict] = []
    video = None
    problems: list[str] = []
    script_seconds = 0.0
    chosen_niche = BASE_NICHE
    for attempt_no, niche_try in enumerate(NICHE_ATTEMPTS, 1):
        print(f"Writing real script attempt {attempt_no}: niche={niche_try!r} type={VIDEO_TYPE!r}", flush=True)
        t_script = time.monotonic()
        try:
            cand, cand_problems = asyncio.run(writer.write_script(niche_try, VIDEO_TYPE, 1, 1, [], []))
        except Exception as exc:
            secs = round(time.monotonic() - t_script, 2)
            writer_attempts.append({"attempt": attempt_no, "niche": niche_try, "seconds": secs,
                                    "error": f"{type(exc).__name__}: {exc}", "accepted": False})
            print("Writer attempt failed:", writer_attempts[-1]["error"], flush=True)
            continue
        secs = round(time.monotonic() - t_script, 2)
        cand_beats = list(cand.get("BEATS") or [])
        cov = script_coverage(cand_beats)
        est = rules.estimate_seconds(cand_beats)
        # Chatterbox runs about 3-4 s slower than the Piper-based estimate.
        # Keep the script near the low end of 64-75 s so both renders fit.
        accepted = (not cand_problems and 15 <= len(cand_beats) <= 17
                    and cov["has_pullup"] and bool(cov["crowd_beats"])
                    and 64.0 <= est <= 70.5)
        writer_attempts.append({"attempt": attempt_no, "niche": niche_try, "seconds": secs,
                                "beats": len(cand_beats), "words": rules.word_count(cand_beats),
                                "estimated_seconds": round(est, 1),
                                "problems": cand_problems, "coverage": cov, "title": cand.get("TITLE"),
                                "accepted": accepted})
        print(f"Writer attempt {attempt_no}: {len(cand_beats)} beats, problems={cand_problems}, "
              f"est={est:.1f}s, has_pullup={cov['has_pullup']}, pullup_beats={cov['pullup_beats']}, "
              f"crowd_beats={cov['crowd_beats']}, accepted={accepted}, {secs:.2f}s", flush=True)
        if accepted:
            video, problems, script_seconds, chosen_niche = cand, cand_problems, secs, niche_try
            break
    if video is None:
        raise RuntimeError(f"real writer did not produce both a pull-up beat and a crowd beat after {len(NICHE_ATTEMPTS)} attempts")
    result["niche"] = chosen_niche
    result["writer_attempts"] = writer_attempts
    beats = list(video.get("BEATS") or [])
    words = rules.word_count(beats)
    result["coverage"] = script_coverage(beats)
    result["script"] = {
        "seconds": script_seconds, "problems": problems, "beats": len(beats), "words": words,
        "estimated_seconds": round(rules.estimate_seconds(beats), 1),
        "title": video.get("TITLE"), "subtitle": video.get("SUBTITLE"), "slug": video.get("slug"),
        "type": video.get("TYPE"),
        "actions": [{"index": i, "sentence": b.get("sentence"), "scene": b.get("scene"),
                     "action": b.get("action"), "actors": b.get("actors")} for i, b in enumerate(beats)],
        "video": video,
    }
    (OUT / "script.json").write_text(json.dumps(video, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Real script: {len(beats)} beats, {words} words, est {rules.estimate_seconds(beats):.1f}s, "
          f"written in {script_seconds:.2f}s, problems={problems}", flush=True)
    if len(beats) < 15 or len(beats) > 17:
        raise RuntimeError(f"real script has {len(beats)} beats; expected 15-17")
    if not result["coverage"]["has_pullup"] or not result["coverage"]["crowd_beats"]:
        raise RuntimeError(f"real script is missing required scenes: {result['coverage']}")
    print("Scene coverage:", json.dumps(result["coverage"]), flush=True)

    # Real voice timer and exact plan capture.
    orig_chatterbox = engine._chatterbox_beats
    voice_times: list[float] = []

    def timed_chatterbox(voice_mod, sentences):
        t0 = time.monotonic()
        try:
            return orig_chatterbox(voice_mod, sentences)
        finally:
            voice_times.append(time.monotonic() - t0)

    engine._chatterbox_beats = timed_chatterbox

    orig_openbone_render = openbone_bridge.render_animation

    def capture_openbone_render(**kw):
        res = orig_openbone_render(**kw)
        try:
            plan_path = Path(kw["work"]) / "openbone.plan.json"
            if plan_path.exists():
                dest = OUT / f"{Path(kw['out_path']).stem}.plan.json"
                dest.write_text(plan_path.read_text(encoding="utf-8"), encoding="utf-8")
        except Exception as exc:
            print("plan capture warning:", exc, flush=True)
        return res

    openbone_bridge.render_animation = capture_openbone_render

    runs: dict = {}

    def render_run(label: str, renderer: str, preset: str | None) -> tuple[dict, dict, Path]:
        out = OUT / f"{label}.mp4"
        os.environ["ENGINE3_RENDERER"] = renderer
        if preset:
            os.environ["ENGINE3_OPENBONE_PRESET"] = preset
        voice_times.clear()
        base.CAPTURE.lines.clear()
        print(f"\n=== Rendering {label}: renderer={renderer} preset={preset} ===", flush=True)
        t0 = time.monotonic()
        engine3_render.render_video(video, str(out), seed=SEED, handle=HANDLE)
        wall = round(time.monotonic() - t0, 2)
        stats = json.loads(json.dumps(engine.LAST_RENDER_STATS))
        voice_seconds = round(sum(voice_times), 2) if voice_times else None
        probe_data = base.probe(out) if out.exists() else {}
        logs = list(base.CAPTURE.lines)
        anim = (stats.get("openbone") if renderer == "openbone" else stats.get("anime")) or {}
        picture = anim.get("picture_seconds")
        mux = anim.get("mux_seconds")
        if renderer == "anime":
            picture = anim.get("animation_seconds")
            mux = None
        run = {
            "label": label, "preset": preset, "renderer_requested": renderer,
            "renderer_used": stats.get("renderer"), "voice": stats.get("voice"),
            "silent": stats.get("silent"), "voice_seconds": voice_seconds,
            "picture_seconds": picture, "mux_seconds": mux,
            "render_seconds": wall, "returned_seconds": round(float(stats.get("total") or 0), 2),
            "beats": stats.get("beats"), "captions": stats.get("captions"),
            "audio_seconds": stats.get("audio_seconds"),
            "frames_rendered": anim.get("frames") or anim.get("frames_rendered"),
            "animation_seconds": anim.get("animation_seconds"),
            "full_seconds": anim.get("full_seconds"), "probe": probe_data,
            "in_64_75_window": 64.0 <= float(probe_data.get("seconds") or 0) <= 75.0,
            "warnings": [ln for ln in logs if "failed" in ln.lower() or "falling back" in ln.lower() or "not found" in ln.lower()],
            "voice_log": next((ln for ln in logs if "voice:" in ln or "Chatterbox voice" in ln), ""),
            "render_log": next((ln for ln in logs if "Engine 3 " in ln), ""),
            "stats": stats, "log_tail": logs[-20:],
        }
        runs[label] = run
        for line in logs:
            print(line, flush=True)
        print(f"{label}: wall={wall}s voice={voice_seconds}s picture={picture}s mux={mux}s "
              f"duration={probe_data.get('seconds')}s frames={probe_data.get('frames_read')} "
              f"path={stats.get('renderer')} voice_used={stats.get('voice')}", flush=True)
        return run, stats, out

    ob_medium, _, ob_medium_mp4 = render_run("openbone-medium", "openbone", PRODUCTION_PRESET)
    ob_veryfast, _, ob_veryfast_mp4 = render_run("openbone-veryfast", "openbone", "veryfast")
    for run, mp4 in ((ob_medium, ob_medium_mp4), (ob_veryfast, ob_veryfast_mp4)):
        if run["renderer_used"] != "openbone":
            raise RuntimeError(f"{run['label']} did not use OpenBone (used {run['renderer_used']}); logs={run['log_tail']}")
        if run["voice"] != "chatterbox":
            raise RuntimeError(f"{run['label']} voice was {run['voice']!r}, expected chatterbox")
        if not run["probe"].get("seconds"):
            raise RuntimeError(f"{run['label']} produced no readable mp4: {mp4}")
        if run["beats"] != len(beats):
            raise RuntimeError(f"{run['label']} rendered {run['beats']} beats, expected {len(beats)}")
        if run["probe"].get("video_size") != "1080x1920" or run["probe"].get("audio_codec") != "aac" or run["probe"].get("audio_rate") != "44100":
            raise RuntimeError(f"{run['label']} media probe mismatch: {run['probe']}")
    # The production medium render must be in the normal 64-75 s window.
    # veryfast is a comparison render; its voice is sampled separately and may differ slightly.
    if not ob_medium["in_64_75_window"]:
        raise RuntimeError(f"openbone-medium is {ob_medium['probe'].get('seconds')}s; expected 64-75s")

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
        "openbone_medium": table_row("openbone_medium", PRODUCTION_PRESET, "openbone", script_seconds, ob_medium),
        "openbone_veryfast": table_row("openbone_veryfast", "veryfast", "openbone", script_seconds, ob_veryfast),
    }
    if anime_medium is not None and anime_medium["renderer_used"] == "anime":
        row = table_row("anime_medium", PRODUCTION_PRESET, "anime", script_seconds, anime_medium)
        row["mux_note"] = "anime.py muxes inside the render wall but does not time it separately; mux is in other_seconds"
        row["mux_and_overhead_seconds"] = round(
            float(anime_medium["render_seconds"]) - float(anime_medium["voice_seconds"] or 0)
            - float(anime_medium["picture_seconds"] or 0), 2)
        result["table"]["anime_medium"] = row

    # 4) Inspect the exact plan of the production OpenBone render.
    plan_path = OUT / "openbone-medium.plan.json"
    if not plan_path.exists():
        raise RuntimeError("OpenBone production plan was not captured")
    inspect_out = OUT / "render-checks.json"
    node = openbone_bridge.node_bin() or "node"
    proc = subprocess.run(
        [node, str(HERE / "inspect_plan.mjs"), str(plan_path), str(inspect_out)],
        cwd=str(HERE), capture_output=True, text=True,
    )
    if proc.returncode not in (0, 1) or not inspect_out.exists():
        raise RuntimeError(f"inspect_plan failed ({proc.returncode}): {(proc.stderr or proc.stdout)[-1200:]}")
    render_checks = json.loads(inspect_out.read_text(encoding="utf-8"))
    result["render_checks"] = render_checks
    print("Render checks:", json.dumps(render_checks, indent=2), flush=True)
    if not render_checks.get("ok"):
        raise RuntimeError("OpenBone pull-up/crowd render checks failed: " + json.dumps(render_checks)[:1800])

    # 5) Stills and contact sheets.
    duration = float(ob_medium["probe"]["seconds"])
    beats_meta = (ob_medium["stats"].get("openbone") or {}).get("beats_meta") or []
    result["stills"] = base.collect_stills(ob_medium_mp4, duration, [
        {**b, "scene": (beats[i].get("scene") if i < len(beats) else "")}
        for i, b in enumerate(beats_meta)
    ])
    result["stills"].update(collect_focus_stills(ob_medium_mp4, duration, render_checks))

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
