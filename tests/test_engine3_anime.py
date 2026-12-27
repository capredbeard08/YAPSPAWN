"""Engine 3 anime animation: pull-up biomechanics, actor actions, scene build."""
import json
import math
from pathlib import Path

from app.engine3 import actions, anime, rig
from app.engine3.rules import repair_video

ANIME_DIR = Path(__file__).resolve().parents[1] / "backend" / "app" / "engine3" / "anime"
ACTOR = json.loads((ANIME_DIR / "actor.toon.json").read_text())


def _bone(name):
    return next(b for b in ACTOR["skeleton"] if b["id"] == name)


def test_fixed_pullup_geometry_is_rigged_in_actor_file():
    assert _bone("armL1")["from"] == [-30, -318] and _bone("armL2")["to"] == [-54, -164]
    assert _bone("armR1")["from"] == [30, -318] and _bone("armR2")["to"] == [54, -164]
    assert _bone("hips")["from"] == [0, -190] and _bone("spine")["to"] == [0, -330]
    heads = {p["id"]: p for p in ACTOR["parts"]}
    assert heads["head"]["type"] == "rigid"
    iks = {i["id"]: i for i in ACTOR["ik"]}
    assert set(iks) == {"handL", "handR", "footL", "footR"}
    assert iks["handL"]["bones"] == ["armL1", "armL2"] and iks["handR"]["bones"] == ["armR1", "armR2"]


def test_pullup_bottom_arms_straight_chin_below_bar_body_vertical_feet_off_ground():
    p = rig.pullup_pose(rig.ROOT_BOTTOM)
    assert p["bar_overhead"] is True
    assert p["body_vertical"] is True
    assert p["feet_above_ground"] is True
    assert p["chin_above_bar"] is False and p["chin_y"] > rig.BAR_Y
    assert p["elbow_angle_l"] > 160 and p["elbow_angle_r"] > 160  # arms straight
    assert p["arm_span_l"] > rig.ARM_LENGTH - 1.5
    assert p["hand_l"] == (-rig.GRIP_X, rig.BAR_Y) and p["hand_r"] == (rig.GRIP_X, rig.BAR_Y)
    assert p["shoulder_l"][0] + p["shoulder_r"][0] == 0  # straight under the bar


def test_pullup_top_chin_clears_bar_and_elbows_bend_down_at_sides():
    p = rig.pullup_pose(rig.ROOT_TOP)
    assert p["body_vertical"] is True
    assert p["feet_above_ground"] is True
    assert p["chin_above_bar"] is True
    assert p["chin_clearance"] >= 30  # clearly above the bar
    assert p["elbow_angle_l"] < 60 and p["elbow_angle_r"] < 60  # elbows folded
    for shoulder, elbow in ((p["shoulder_l"], p["elbow_l"]), (p["shoulder_r"], p["elbow_r"])):
        assert elbow[1] > shoulder[1] + 50  # elbow below the shoulder
        assert abs(elbow[0]) > abs(shoulder[0])  # elbow out at the side of the body
    # body stays centered and hands stay on the bar for the whole travel
    for ry in (rig.ROOT_BOTTOM, -80.0, -130.0, rig.ROOT_TOP):
        q = rig.pullup_pose(ry)
        assert q["body_vertical"] is True
        assert abs(q["shoulder_l"][0] + q["shoulder_r"][0]) < 1e-6
        assert q["hand_l"] == (-rig.GRIP_X, rig.BAR_Y) and q["hand_r"] == (rig.GRIP_X, rig.BAR_Y)
        assert q["feet_above_ground"] is True


def test_pullup_full_travel_is_visible_and_channels_hit_both_poses():
    assert rig.ROOT_BOTTOM - rig.ROOT_TOP >= 120
    bottom = rig.pullup_channels(rig.ROOT_BOTTOM)
    top = rig.pullup_channels(rig.ROOT_TOP)
    assert bottom["ik.handL.x"] == -28 and bottom["ik.handR.x"] == 28
    assert bottom["ik.handL.y"] == -336 and bottom["ik.handR.y"] == -336
    assert bottom["ik.footL.mix"] == 0 and bottom["ik.footR.mix"] == 0  # legs hang, not planted
    initial, moves = anime._moves("pullup", 3.2, 0)
    assert initial["bones.root.y"] == rig.ROOT_BOTTOM
    roots = [m[2]["bones.root.y"] for m in moves]
    assert rig.ROOT_TOP in roots and rig.ROOT_BOTTOM in roots
    assert all(m[3] == "sineInOut" and m[1] > 0.1 for m in moves)  # smooth eased interpolation


def test_every_action_is_reachable_animated_and_in_catalog():
    arm = math.dist(rig.SHOULDER_L, rig.ARM_L1_END) + math.dist(rig.ARM_L1_END, rig.ARM_L2_END)
    leg = math.dist((-16, -190), (-20, -100)) + math.dist((-20, -100), (-18, -8))

    def target(rest, p, dx, dy):
        return (rest[0] + p[dx], rest[1] + p[dy])

    for name in actions.ACTIONS:
        initial, moves = anime._moves(name, 2.8, 0)
        assert moves, name
        changed = set()
        for _at, dur, p, ease in moves:
            assert dur > 0.05 and ease
            for k in anime.CHANNEL_KEYS:
                if abs(float(p.get(k, 0)) - float(initial.get(k, 0))) > 1e-3:
                    changed.add(k)
            rx, ry = p["bones.root.x"], p["bones.root.y"]
            for side, sx in (("L", -30), ("R", 30)):
                if p["ik.hand" + side + ".mix"] > 0.5:
                    hand = target(rig.HAND_L_REST if side == "L" else rig.HAND_R_REST, p, "ik.hand" + side + ".x", "ik.hand" + side + ".y")
                    assert math.dist((sx + rx, -318 + ry), hand) <= arm + 0.5, (name, side)
                if p["ik.foot" + side + ".mix"] > 0.5:
                    foot = target(rig.FOOT_L_REST if side == "L" else rig.FOOT_R_REST, p, "ik.foot" + side + ".x", "ik.foot" + side + ".y")
                    hip = ((-16 if side == "L" else 16) + rx, -190 + ry)
                    assert math.dist(hip, foot) <= leg + 0.5, (name, side)
        assert changed, f"{name} has no motion"


def test_old_batch_without_action_gets_sensible_action_for_every_beat():
    beats = [
        {"sentence": "Pull yourself up on the bar every day.", "scene": "one", "args": {}},
        {"sentence": "Most people never save a single coin.", "scene": "jar", "args": {}},
        {"sentence": "Climb the stairs one step at a time.", "scene": "stairs", "args": {}},
        {"sentence": "Write your plan on paper tonight.", "scene": "calendar", "args": {"pose": "hold"}},
        {"sentence": "Then count the days.", "scene": "dots", "args": {}},
    ]
    video, _notes = repair_video({"slug": "old", "TYPE": "money truth", "TITLE": ["OLD"], "SUBTITLE": "OLD",
                                  "CAPTION": "c", "TAGS": ["#money"], "BEATS": beats})
    got = [b["action"] for b in video["BEATS"]]
    assert got == ["pullup", "save", "climb", "write", "count"]
    assert all(b["actors"] == [{"action": b["action"], "label": ""}] for b in video["BEATS"])
    for b in video["BEATS"]:
        assert b["action"] in actions.ACTIONS


def test_writer_actions_and_three_actor_labels_are_kept_and_clamped():
    beats = [
        {"sentence": "Three men on three bars.", "scene": "two", "args": {"header": "BARS"},
         "action": "pullup",
         "actors": [{"action": "pullup", "label": "Motivation"}, {"action": "pullup", "label": "Discipline"},
                    {"action": "pullup", "label": "Obsession"}, {"action": "climb", "label": "Extra"}]},
        {"sentence": "Hell nah.", "scene": "one", "args": {}, "action": "bogus action",
         "actors": [{"action": "stop", "label": "hell nah"}, {"action": "nope", "label": "Hmm"}]},
    ]
    video, _notes = repair_video({"slug": "bars", "TYPE": "money truth", "TITLE": ["BARS"], "SUBTITLE": "S",
                                  "CAPTION": "c", "TAGS": ["#money"], "BEATS": beats})
    first, second = video["BEATS"]
    assert len(first["actors"]) == 3  # clamped to 3
    assert [a["label"] for a in first["actors"]] == ["MOTIVATION", "DISCIPLINE", "OBSESSION"]
    assert all(a["action"] == "pullup" for a in first["actors"])
    assert second["action"] == "stop"
    assert second["actors"][0] == {"action": "stop", "label": "HELL NAH"}
    assert second["actors"][1]["action"] == "stop"  # invalid action falls back to the beat action


def test_plan_actors_infers_for_old_beat_without_action_fields():
    assert actions.plan_actors({"scene": "two", "args": {"rpose": "up"}, "sentence": "You win."})[0]["action"] == "celebrate"
    assert actions.plan_actors({"scene": "one", "args": {"prop": "phone"}, "sentence": "Hello."})[0]["action"] == "hold"
    assert actions.plan_actors({"scene": "one", "args": {}, "sentence": "Money, money, money."})[0]["action"] == "money"
    assert len(actions.plan_actors({"scene": "one", "args": {}, "sentence": "x",
                                    "actors": ["run", "jump", "walk", "climb"]})) == 3


def _sample_scene():
    timed = [
        {"sentence": "Money shows up when you save it.", "scene": "one", "args": {"header": "SAVE IT"},
         "action": "money", "actors": [{"action": "money", "label": ""}], "start": 0.6, "end": 4.0},
        {"sentence": "Three men on three bars.", "scene": "two", "args": {"header": "THREE BARS"},
         "action": "pullup",
         "actors": [{"action": "pullup", "label": "Motivation"}, {"action": "pullup", "label": "Discipline"},
                    {"action": "pullup", "label": "Obsession"}], "start": 4.0, "end": 8.5},
        {"sentence": "Discipline says, Hell nah.", "scene": "one", "args": {"header": "HELL NAH"},
         "action": "stop", "actors": [{"action": "stop", "label": "Hell nah"}], "start": 8.5, "end": 12.0},
    ]
    chunks = [(0.6, 2.0, "MONEY SHOWS UP"), (2.0, 4.0, "WHEN YOU SAVE IT"), (4.0, 6.2, "THREE MEN ON THREE BARS"),
              (6.2, 8.5, "MOTIVATION DISCIPLINE OBSESSION"), (8.5, 10.0, "DISCIPLINE SAYS"), (10.0, 12.0, "HELL NAH")]
    return anime.build_scene_document(["MONEY TRUTH"], "HOW TO KEEP MORE", "@handle", timed, chunks, 12.0), timed, chunks


def test_scene_document_has_title_grey_subtitle_yellow_captions_on_voice_times():
    scene, _timed, chunks = _sample_scene()
    assert scene["format"] == "toon-scene" and scene["width"] == 1080 and scene["height"] == 1920
    assert scene["fps"] == 30 and scene["duration"] == 12.0 and scene["background"] == "#000000"
    by_id = {l["id"]: l for l in scene["layers"]}
    assert "MONEY TRUTH" in by_id["title"]["art"] and anime.WHITE in by_id["title"]["art"]
    assert "HOW TO KEEP MORE" in by_id["title"]["art"] and anime.GREY in by_id["title"]["art"]
    caps = [l for l in scene["layers"] if l["id"].startswith("cap_")]
    assert len(caps) == len(chunks)
    for j, (a, b, text) in enumerate(chunks):
        layer = by_id[f"cap_{j}"]
        assert text.upper()[:8] in layer["art"]
        assert anime.YELLOW in layer["art"]
        keys = scene["tracks"][f"layers.cap_{j}.opacity"]
        # caption appears on its real voice chunk start and is gone after the chunk end
        assert any(abs(k[0] - a) < 0.01 and k[1] == 1.0 for k in keys)
        if b < 12.0:
            assert any(abs(k[0] - b) < 0.02 and k[1] == 0.0 for k in keys)
            # the next caption turns on at this same time: no double overlap
            if j + 1 < len(chunks):
                nxt = scene["tracks"][f"layers.cap_{j + 1}.opacity"]
                assert any(abs(k[0] - chunks[j + 1][0]) < 0.01 and k[1] == 1.0 for k in nxt)
        else:
            assert all(k[1] == 1.0 for k in keys if k[0] >= 10.0)  # last caption stays to the end
    assert all("font-family='DejaVu Sans'" in l["art"] for l in scene["layers"] if "<text" in l["art"])


def test_scene_document_animates_all_three_actors_with_their_own_actions_and_labels():
    scene, _timed, _chunks = _sample_scene()
    assert len(scene["actors"]) == 3
    for i in range(3):
        assert f"actors.a{i}.opacity" in scene["tracks"] and f"actors.a{i}.x" in scene["tracks"]
    # three men on three bars: all three visible for beat 2, each with pull-up IK channels
    for i in range(3):
        op = scene["tracks"][f"actors.a{i}.opacity"]
        assert any(abs(k[0] - 4.0) < 0.01 and k[1] == 1.0 for k in op)
        sets = [s for s in scene["script"] if s["actor"] == f"a{i}" and s["action"] == "set"
                and 4.0 <= s["at"] < 8.5 and s["channel"] == "bones.root.y"]
        values = {round(s["value"], 1) for s in sets}
        assert rig.ROOT_BOTTOM in values and rig.ROOT_TOP in values  # full pull-up travel per man
        assert any(s.get("duration", 0) > 0.2 for s in sets)  # smooth move, not a jump cut
    labels = {l["id"]: l for l in scene["layers"] if l["id"].startswith("label_1_")}
    assert len(labels) == 3
    assert "MOTIVATION" in labels["label_1_0"]["art"]
    assert "DISCIPLINE" in labels["label_1_1"]["art"]
    assert "OBSESSION" in labels["label_1_2"]["art"]
    rack = next(l for l in scene["layers"] if l["id"] == "rack_1")
    assert rack["art"].count("<rect") >= 3  # three bars (one bar + posts per man)
    # each beat has its own header and every beat carries action writes for its active actor
    for i in range(3):
        assert f"layers.hdr_{i}.opacity" in scene["tracks"]
        assert any(s["actor"] == "a0" and s["action"] == "set" and abs(s["at"] - [0.6, 4.0, 8.5][i]) < 0.01
                   for s in scene["script"])
    # one man left in beat 3: only a0 visible after 8.5
    for i in (1, 2):
        op = scene["tracks"][f"actors.a{i}.opacity"]
        assert any(abs(k[0] - 8.5) < 0.01 and k[1] == 0.0 for k in op)
    assert any(l["id"] == "label_2_0" and "HELL NAH" in l["art"] for l in scene["layers"])


def test_scene_document_keeps_smooth_easing_and_stays_valid_json_for_every_beat():
    scene, timed, _chunks = _sample_scene()
    json.dumps(scene)  # serialisable
    assert len(timed) == 3
    moves = [s for s in scene["script"] if s["action"] == "set" and s.get("duration")]
    assert moves and all(s["ease"] in ("sineInOut", "easeInOut", "easeOut", "easeIn") for s in moves)
    assert all(s["duration"] >= 0.05 for s in moves)
    assert "checks" not in scene  # `toon validate` rejects unknown keys


def test_anime_package_and_worker_workflow_install_toon():
    pkg = json.loads((ANIME_DIR / "package.json").read_text())
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    assert "@anime-studio/cli" in deps
    assert (ANIME_DIR / "package-lock.json").exists()
    assert (ANIME_DIR / "fonts" / "DejaVuSans-Bold.ttf").exists() and (ANIME_DIR / "fonts" / "DejaVuSans.ttf").exists()
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github" / "workflows" / "engine3-worker.yml").read_text()
    assert "actions/setup-node@v4" in workflow and 'node-version: "22"' in workflow
    assert "npm ci --prefix backend/app/engine3/anime" in workflow
    assert "fontconfig" in workflow
