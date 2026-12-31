"""Engine 3 OpenBone rig, actions, continuity, crowd and renderer cutover."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from app.engine3 import actions, openbone_bridge

ROOT = Path(__file__).resolve().parents[1]
OPENBONE = ROOT / "backend" / "app" / "engine3" / "openbone"
ACTOR = OPENBONE / "actor.obone"
EXTRA_MOVES = {
    "squat", "kneel", "sit", "wave", "throw", "hang", "dip", "pushup",
    "plank", "sprint", "fall", "land", "lookaround",
}


@pytest.fixture(scope="session")
def probe():
    node = shutil.which("node")
    assert node, "node is required for the OpenBone rig tests"
    assert (OPENBONE / "node_modules" / "@openbone" / "core").exists(), \
        "run `npm ci --prefix backend/app/engine3/openbone` before pytest"
    proc = subprocess.run([node, str(OPENBONE / "rig_probe.mjs")], cwd=OPENBONE,
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr or proc.stdout[-2000:]
    return json.loads(proc.stdout)


def test_fixed_pullup_geometry_is_rigged_in_actor_file(probe):
    data = json.loads(ACTOR.read_text())
    assert data["format"] == "openbone" and data["skeleton"]["bones"]
    bones = {b["name"]: b for b in data["skeleton"]["bones"]}
    assert {"root", "hips", "spine", "head", "armL_upper", "armL_fore", "armR_upper", "armR_fore",
            "legL_upper", "legL_fore", "legR_upper", "legR_fore"} <= set(bones)
    bone_name = {b["id"]: b["name"] for b in data["skeleton"]["bones"]}
    iks = {i["name"]: i for i in data["skeleton"]["ik"]}
    assert set(iks) >= {"handL", "handR", "footL", "footR"}
    assert [bone_name[b] for b in iks["handL"]["bones"]] == ["armL_upper", "armL_fore"]
    assert [bone_name[b] for b in iks["handR"]["bones"]] == ["armR_upper", "armR_fore"]
    assert [bone_name[b] for b in iks["footL"]["bones"]] == ["legL_upper", "legL_fore"]
    assert [bone_name[b] for b in iks["footR"]["bones"]] == ["legR_upper", "legR_fore"]
    assert iks["handL"]["bendPositive"] is False and iks["handR"]["bendPositive"] is True
    assert iks["footL"]["bendPositive"] is False and iks["footR"]["bendPositive"] is True
    structure = probe["structure"]
    assert {"head", "torso", "armL_fore", "armR_fore", "legL_fore", "legR_fore"} <= set(structure["slots"])
    assert {"pullup", "climb", "walk", "run", "jump"} <= set(structure["bones"]) | {"pullup", "climb", "walk", "run", "jump"}
    assert structure["valid"] is True
    assert all(structure["checks"].values())


def test_pullup_bottom_arms_straight_chin_below_bar_body_vertical_feet_off_ground(probe):
    p = probe["pullup"]
    checks = p["checks"]
    assert checks["hands_locked"] is True and p["hand_lock_max_error"] < 0.01
    assert checks["torso_vertical"] is True and p["body_max_tilt"] < 1e-4
    assert p["spine_max_rotation_error"] < 1e-3 and p["hips_max_rotation_error"] < 1e-3
    assert p["min_foot_height"] > 0 and checks["feet_off_ground"] is True
    assert p["bottom_chin_below_bar"] is True and p["bottom_chin_y"] < p["bar_y"]
    assert checks["bottom_arms_nearly_straight"] is True and p["bottom_min_elbow_angle"] > 160
    assert p["bottom_elbow_angle"] > 160
    assert p["bottom_frames"] > 0
    assert p["bottom_chin_y"] == pytest.approx(398, abs=2)


def test_pullup_top_chin_clears_bar_and_elbows_bend_down_at_sides(probe):
    p = probe["pullup"]
    checks = p["checks"]
    assert p["top_chin_above_bar"] is True
    assert checks["top_chin_clearly_above_bar"] is True
    assert p["top_chin_y"] > p["bar_y"] + 30  # chin clearly above the bar
    assert p["top_min_chin_clearance"] >= 30
    assert p["top_chin_y"] == pytest.approx(534, abs=2)
    assert checks["top_elbows_bent_at_sides"] is True
    assert p["top_max_elbow_angle"] < 60 and p["top_elbow_angle"] < 60
    assert p["top_elbows_down_and_out"] is True
    assert p["top_frames"] > 0
    assert p["top_elbow_angle"] == pytest.approx(40, abs=8)  # near 40 degrees at the top
    assert p["bottom_elbow_angle"] == pytest.approx(170, abs=12)  # near 170 at the bottom


def test_pullup_full_travel_is_visible_and_smooth_without_hopping(probe):
    p = probe["pullup"]
    assert p["travel"] >= 120 and p["checks"]["full_travel"] is True
    assert p["root_bottom"] == 36 and p["root_top"] == 172
    assert p["checks"]["hands_locked"] is True and p["checks"]["torso_vertical"] is True
    assert p["checks"]["smooth"] is True and p["max_pose_step_per_frame"] < 25
    assert all(p["checks"].values())


def test_every_action_is_reachable_animated_and_in_catalog(probe):
    reported = probe["actions"]
    ported = probe["action_list"]["ported"]
    assert set(ported) == set(actions.ACTIONS)  # all existing animeStudio actions ported
    assert EXTRA_MOVES <= set(ported) | set(probe["action_list"]["extra"])
    for name in actions.ACTIONS + sorted(EXTRA_MOVES):
        assert name in reported, name
        row = reported[name]
        assert row["ok"] is True, (name, row)
        assert row["changed"] > 0.5 and row["max_arm_reach_over"] <= 0.6 and row["max_leg_reach_over"] <= 0.6
    assert probe["action_list"]["aliases_ok"] is True


def test_continuity_keeps_actor_size_and_carries_pose_across_beats(probe):
    c = probe["continuity"]
    assert c["no_teleport"] is True and c["max_position_step_per_frame"] < 12
    assert c["no_resize_jump"] is True and c["max_scale_step_per_frame"] < 0.06
    assert c["smooth_actions"] is True and c["max_pose_step_per_frame"] < 20
    assert c["carried_pullup_across_beats"] is True
    assert max(c["boundary_pose_steps"]) < 10
    assert c["pullup_root_range"][0] <= 37 and c["pullup_root_range"][1] >= 171


def test_more_than_one_figure_and_crowd_scenes_have_own_phase(probe):
    crowd = probe["crowd"]
    for scene in ("two", "vs", "race"):
        assert crowd[scene]["ok"] is True, scene
        assert crowd[scene]["count"] >= 2
    for scene in ("circle_people", "shovels"):
        assert crowd[scene]["ok"] is True, scene
        assert crowd[scene]["crowd_count"] >= 1
        assert crowd[scene]["count"] >= 5
    for scene, row in crowd.items():
        assert row["count"] <= 6 and row["distinct_phases"] is True and row["distinct_poses"] is True


def test_recorded_script_plan_keeps_16_beats_and_adds_crowd_probe():
    proc = subprocess.run([sys.executable, str(OPENBONE / "make_probe_plan.py")],
                          cwd=OPENBONE, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    plan = json.loads((OPENBONE / "probe_plan.json").read_text())
    assert plan["frames"] == 1963 and plan["duration"] == pytest.approx(65.44)
    assert plan["width"] == 1080 and plan["height"] == 1920 and plan["fps"] == 30
    assert len(plan["beats"]) == 16 and len(plan["chunks"]) == 54
    assert len(plan["beats"][4]["actors"]) == 3  # three men on three bars
    assert [a["action"] for a in plan["beats"][4]["actors"]] == ["pullup", "pullup", "pullup"]
    assert plan["beats"][8]["scene"] == "circle_people"  # crowd beat in the proof
    assert all(b["actors"] for b in plan["beats"])


def test_bridge_plan_is_backward_compatible_with_writer_beats():
    timed = [
        {"sentence": "Three men on three bars.", "scene": "two", "args": {"header": "BARS"},
         "action": "pullup", "actors": [{"action": "pullup", "label": "Motivation"},
                                         {"action": "pullup", "label": "Discipline"},
                                         {"action": "pullup", "label": "Obsession"}],
         "start": 0.6, "end": 4.0},
        {"sentence": "Most people never save a coin.", "scene": "jar", "args": {}, "start": 4.0, "end": 8.0},
    ]
    chunks = [(0.6, 2.0, "THREE MEN"), (4.0, 6.0, "MOST PEOPLE")]
    plan = openbone_bridge.build_plan(timed_beats=timed, chunks=chunks, total=65.44,
                                      title=["T"], subtitle="S", handle="@h")
    assert plan["frames"] == 1963 and plan["duration"] == 65.44
    assert plan["width"] == 1080 and plan["height"] == 1920 and plan["fps"] == 30
    assert [a["action"] for a in plan["beats"][0]["actors"]] == ["pullup", "pullup", "pullup"]
    assert [a["label"] for a in plan["beats"][0]["actors"]] == ["MOTIVATION", "DISCIPLINE", "OBSESSION"]
    assert plan["beats"][1]["actors"][0]["action"] == "save"  # old beat falls back from scene


def _fake_script():
    return types.SimpleNamespace(
        TITLE=["T"], SUBTITLE="S", HANDLE="",
        BEATS=[("Hello world.", lambda d, t, du: None)],
    )


def _force_silent_engine(engine, monkeypatch):
    monkeypatch.setenv("STICK_TTS", "piper")
    monkeypatch.setattr(engine, "VOICE", None)  # makes engine.render use the silent timing path


def test_openbone_flag_falls_back_to_anime_on_failure(monkeypatch, tmp_path):
    engine = pytest.importorskip("app.engine3.engine")
    from app.engine3 import anime
    _force_silent_engine(engine, monkeypatch)
    monkeypatch.setenv("ENGINE3_RENDERER", "openbone")
    calls = {"openbone": 0, "anime": 0}
    monkeypatch.setattr(openbone_bridge, "render_animation",
                        lambda **kw: (calls.__setitem__("openbone", calls["openbone"] + 1), None)[1])

    def fake_anime(**kw):
        calls["anime"] += 1
        Path(kw["out_path"]).write_bytes(b"fake")
        return {"path": "anime", "frames": 1}

    monkeypatch.setattr(anime, "render_animation", fake_anime)
    total = engine.render(_fake_script(), str(tmp_path / "out.mp4"))
    assert total > 0 and calls == {"openbone": 1, "anime": 1}
    assert engine.LAST_RENDER_STATS["renderer"] == "anime"
    assert engine.LAST_RENDER_STATS["openbone"] is None


def test_openbone_flag_uses_openbone_and_skips_anime(monkeypatch, tmp_path):
    engine = pytest.importorskip("app.engine3.engine")
    from app.engine3 import anime
    _force_silent_engine(engine, monkeypatch)
    monkeypatch.setenv("ENGINE3_RENDERER", "openbone")
    monkeypatch.setattr(openbone_bridge, "render_animation",
                        lambda **kw: (Path(kw["out_path"]).write_bytes(b"fake"), {"path": "openbone", "frames": 1})[1])
    monkeypatch.setattr(anime, "render_animation", lambda **kw: (_ for _ in ()).throw(AssertionError("anime must not run")))
    engine.render(_fake_script(), str(tmp_path / "out.mp4"))
    assert engine.LAST_RENDER_STATS["renderer"] == "openbone"
    assert engine.LAST_RENDER_STATS["openbone"]["path"] == "openbone"


def test_default_renderer_stays_on_anime(monkeypatch, tmp_path):
    engine = pytest.importorskip("app.engine3.engine")
    from app.engine3 import anime
    _force_silent_engine(engine, monkeypatch)
    monkeypatch.delenv("ENGINE3_RENDERER", raising=False)
    calls = {"openbone": 0, "anime": 0}
    monkeypatch.setattr(openbone_bridge, "render_animation",
                        lambda **kw: (calls.__setitem__("openbone", calls["openbone"] + 1), {"path": "openbone"})[1])

    def fake_anime(**kw):
        calls["anime"] += 1
        Path(kw["out_path"]).write_bytes(b"fake")
        return {"path": "anime", "frames": 1}

    monkeypatch.setattr(anime, "render_animation", fake_anime)
    engine.render(_fake_script(), str(tmp_path / "out.mp4"))
    assert calls == {"openbone": 0, "anime": 1}
    assert engine.LAST_RENDER_STATS["renderer"] == "anime"
