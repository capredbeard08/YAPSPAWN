"""Script rules for Engine 3: normalisation, checks, mix and posting files.

Ports the originality/length checks from the skill's render_batch.py and keeps
every script in the batch format:
  dict(slug, TYPE, TITLE=[..], SUBTITLE, CAPTION, TAGS, BEATS=[{"sentence", "scene", "args"}])
"""
from __future__ import annotations

import csv
import datetime
import io
import re

from .actions import clean_action, infer_action, normalize_actors
from .scenes import FALLBACK_SCENES, SCENE_NAMES, clean_args, scene_name

DEFAULT_NICHE = "money, mindset and psychology"
TYPES = [
    "money truth",
    "best-friend challenge",
    "parable",
    "business or psychology story",
    "the number that shocks",
]
# Target share of each format in a batch (for 10: 3, 2, 2, 2, 1).
MIX_WEIGHTS = [0.3, 0.2, 0.2, 0.2, 0.1]
MIN_SECONDS = 61.0
TARGET_MIN_SECONDS = 64.0
TARGET_MAX_SECONDS = 75.0
DEFAULT_TAGS = ["#money", "#mindset", "#psychology", "#motivation", "#moneytips", "#success"]


def norm(s: object) -> str:
    return re.sub(r"[^a-z0-9 ]", "", str(s or "").lower()).strip()


def normalize_type(value: object) -> str:
    text = str(value or "").strip().lower()
    for t in TYPES:
        if text == t:
            return t
    aliases = {
        "money": "money truth", "money_truth": "money truth", "truth": "money truth",
        "challenge": "best-friend challenge", "best friend challenge": "best-friend challenge",
        "best_friend_challenge": "best-friend challenge", "friend": "best-friend challenge",
        "parable": "parable", "story": "business or psychology story",
        "business": "business or psychology story", "psychology": "business or psychology story",
        "business or psychology story": "business or psychology story",
        "number": "the number that shocks", "number that shocks": "the number that shocks",
        "the_number_that_shocks": "the number that shocks",
    }
    if text in aliases:
        return aliases[text]
    for t in TYPES:
        if t in text:
            return t
    return ""


def mix_for_count(count: int) -> list[str]:
    """Format plan for a batch. For 10 videos: 3 / 2 / 2 / 2 / 1."""
    count = max(1, int(count))
    raw = [count * w for w in MIX_WEIGHTS]
    base = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: raw[i] - base[i], reverse=True)
    for i in order[: count - sum(base)]:
        base[i] += 1
    if count >= len(TYPES):
        for i in range(len(base)):
            if base[i] == 0:
                donor = max(range(len(base)), key=lambda j: base[j])
                base[donor] -= 1
                base[i] += 1
    plan: list[str] = []
    for t, n in zip(TYPES, base):
        plan.extend([t] * n)
    return plan


def estimate_seconds(beats: list[dict]) -> float:
    """Same estimate as render_batch.check: Piper speaks ~3.1-3.4 words/s."""
    return 0.6 + 0.8 + sum(max(1.6, len(str(b.get("sentence", "")).split()) / 3.1) + 0.75 for b in beats)


def word_count(beats: list[dict]) -> int:
    return sum(len(str(b.get("sentence", "")).split()) for b in beats)


def _slugify(text: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:60] or fallback


def _title_lines(raw: object, fallback: str) -> list[str]:
    if isinstance(raw, list):
        lines = [str(x).strip().upper() for x in raw if str(x).strip()]
    elif isinstance(raw, str):
        lines = [raw.strip().upper()]
    else:
        lines = []
    lines = [re.sub(r"\s+", " ", line) for line in lines if line][:2]
    if not lines:
        lines = [fallback.upper()[:18]]
    return lines


def _tags(raw: object) -> list[str]:
    if isinstance(raw, str):
        items = re.split(r"[,\s]+", raw)
    elif isinstance(raw, list):
        items = [str(x) for x in raw]
    else:
        items = []
    out: list[str] = []
    for item in items:
        word = re.sub(r"[^A-Za-z0-9_]", "", item.strip().lstrip("#"))
        if not word or len(word) > 28:
            continue
        tag = "#" + word
        if any(t.lower() == tag.lower() for t in out):
            continue
        out.append(tag)
        if len(out) >= 6:
            break
    for extra in DEFAULT_TAGS:
        if len(out) >= 4:
            break
        if not any(t.lower() == extra.lower() for t in out):
            out.append(extra)
    return out[:6]


def normalize_beats(raw_beats: object) -> tuple[list[dict], list[str]]:
    """Turn model beats into safe beats. Unknown scenes are mapped, never crash at render."""
    problems: list[str] = []
    beats: list[dict] = []
    if not isinstance(raw_beats, list):
        return [], ["BEATS must be a list of 15-17 beats."]
    for index, item in enumerate(raw_beats[:17]):
        if isinstance(item, dict):
            sentence = str(item.get("sentence") or item.get("text") or "").strip()
            raw_scene = item.get("scene")
            raw_args = item.get("args") or {}
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            sentence = str(item[0] or "").strip()
            raw_scene = item[1]
            raw_args = item[2] if len(item) > 2 and isinstance(item[2], dict) else {}
        else:
            continue
        if not sentence:
            continue
        sentence = re.sub(r"\s+", " ", sentence)
        name = scene_name(raw_scene)
        if name is None:
            name = FALLBACK_SCENES[index % len(FALLBACK_SCENES)][0]
            raw_args = dict(FALLBACK_SCENES[index % len(FALLBACK_SCENES)][1])
            problems.append(f'beat {index + 1}: unknown scene "{raw_scene}" was mapped to "{name}"')
        args = clean_args(name, raw_args)
        if isinstance(item, dict):
            raw_action = item.get("action")
            raw_actors = item.get("actors")
        elif isinstance(item, (list, tuple)) and len(item) > 3:
            raw_action, raw_actors = item[3], None
        else:
            raw_action, raw_actors = None, None
        fallback = clean_action(raw_action) or infer_action(name, args, sentence)
        if isinstance(raw_actors, list) and not clean_action(raw_action):
            first_valid = next((clean_action(a.get("action")) for a in raw_actors
                                if isinstance(a, dict) and clean_action(a.get("action"))), None)
            if first_valid:
                fallback = first_valid
        actors = normalize_actors(raw_actors, fallback) or [{"action": fallback, "label": ""}]
        action = clean_action(raw_action) or actors[0]["action"]
        beats.append({"sentence": sentence, "scene": name, "args": args,
                      "action": action, "actors": actors})
    if len(raw_beats) > 17:
        problems.append("more than 17 beats were trimmed")
    return beats, problems


def repair_video(raw: dict, index: int = 1, forced_type: str = "", used_slugs: set | None = None) -> tuple[dict, list[str]]:
    """Coerce one model object into the batch format. Returns (video, notes)."""
    notes: list[str] = []
    beats, beat_notes = normalize_beats(raw.get("BEATS") or raw.get("beats"))
    notes.extend(beat_notes)
    title = _title_lines(raw.get("TITLE") or raw.get("title"), f"Video {index}")
    subtitle = re.sub(r"\s+", " ", str(raw.get("SUBTITLE") or raw.get("subtitle") or "").strip().upper())[:35]
    if not subtitle:
        subtitle = "WATCH THIS"
    caption = re.sub(r"\s+", " ", str(raw.get("CAPTION") or raw.get("caption") or "").strip())
    if not caption:
        caption = " ".join(title).title() + "."
    seen = used_slugs if used_slugs is not None else set()
    slug = _slugify(str(raw.get("slug") or ""), f"video-{index}")
    base_slug = slug
    n = 2
    while slug in seen:
        slug = f"{base_slug}-{n}"
        n += 1
    seen.add(slug)
    video = {
        "slug": slug,
        "TYPE": forced_type or normalize_type(raw.get("TYPE") or raw.get("type")) or TYPES[(index - 1) % len(TYPES)],
        "TITLE": title,
        "SUBTITLE": subtitle,
        "CAPTION": caption,
        "TAGS": _tags(raw.get("TAGS") or raw.get("tags")),
        "BEATS": beats,
    }
    return video, notes


def ensure_scene_variety(video: dict, minimum: int = 4) -> list[str]:
    """Give a script at least `minimum` different scene types by swapping repeats for safe scenes."""
    notes: list[str] = []
    beats = video.get("BEATS") or []
    if not beats:
        return notes
    seen = {b["scene"] for b in beats}
    if len(seen) >= minimum:
        return notes
    for beat in beats:
        if len(seen) >= minimum:
            break
        for i, (name, args) in enumerate(FALLBACK_SCENES):
            if name not in seen:
                beat["scene"] = name
                beat["args"] = dict(args)
                seen.add(name)
                notes.append(f'scene variety: added "{name}"')
                break
    return notes


def check_video(video: dict, history: set[str], seen_titles: set[str], hooks: set[str]) -> list[str]:
    """Originality and length checks for one script (same rules as render_batch.check)."""
    probs: list[str] = []
    title = " ".join(video.get("TITLE") or [])
    beats = video.get("BEATS") or []
    words = word_count(beats)
    est = estimate_seconds(beats)
    if est < MIN_SECONDS:
        probs.append(
            f"about {est:.0f}s ({words} words). TikTok Creator Rewards needs 1 minute+. "
            "Add beats (aim 175-200 words, 15-17 beats)."
        )
    if est > 170:
        probs.append(f"about {est:.0f}s. Keep Shorts under 3 minutes; 60-90s is the sweet spot.")
    if len(beats) < 15 or len(beats) > 17:
        probs.append(f"{len(beats)} beats; use 15-17 beats.")
    if norm(title) in seen_titles or norm(title) in history:
        probs.append(f"title already used ({title}). Pick a new topic.")
    hook = norm(beats[0]["sentence"])[:40] if beats else ""
    if hook and hook in hooks:
        probs.append("opening line repeats another video's hook.")
    scenes = {b.get("scene") for b in beats}
    if len(scenes) < 4:
        probs.append(f"only {len(scenes)} scene types. Use at least 4 different scenes so videos don't look identical.")
    if not video.get("CAPTION"):
        probs.append("missing CAPTION.")
    if not video.get("TAGS"):
        probs.append("missing TAGS.")
    return probs


def check_batch(videos: list[dict], history: list[str] | set[str] | None = None) -> list[str]:
    """Batch-level check ported from render_batch.check (titles, hooks, length, scenes, mix)."""
    probs: list[str] = []
    seen_titles: set[str] = set()
    hooks: set[str] = set()
    used = {norm(h) for h in (history or [])}
    for n, v in enumerate(videos, 1):
        for p in check_video(v, used, seen_titles, hooks):
            probs.append(f"{n} {v.get('slug', '')}: {p}")
        title = " ".join(v.get("TITLE") or [])
        seen_titles.add(norm(title))
        beats = v.get("BEATS") or []
        if beats:
            hooks.add(norm(beats[0]["sentence"])[:40])
    types_ = [normalize_type(v.get("TYPE")) or v.get("TYPE") or "?" for v in videos]
    for t in set(types_):
        if types_.count(t) > max(3, len(videos) // 3 + 1):
            probs.append(f"Too many '{t}' videos in one batch ({types_.count(t)}). Mix the formats.")
    return probs


def posting_sheet_rows(videos: list[dict]) -> list[dict]:
    rows: list[dict] = []
    for n, v in enumerate(videos, 1):
        rows.append({
            "n": n,
            "file": v.get("slug", f"video-{n}") + ".mp4",
            "seconds": v.get("seconds", ""),
            "type": v.get("TYPE", ""),
            "title": " ".join(v.get("TITLE") or []),
            "on_screen": " / ".join(v.get("TITLE") or []) + " | " + str(v.get("SUBTITLE") or ""),
            "caption": v.get("CAPTION", ""),
            "hashtags": " ".join(v.get("TAGS") or []),
            "status": "ready - not posted",
        })
    return rows


def build_posting_sheet(videos: list[dict]) -> str:
    rows = posting_sheet_rows(videos)
    if not rows:
        return ""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def build_captions_md(videos: list[dict], when: datetime.date | None = None) -> str:
    rows = posting_sheet_rows(videos)
    day = when or datetime.date.today()
    out = [f"# Batch {day}: {len(rows)} videos, not posted\n"]
    for r in rows:
        out.append(f"## {r['file']} ({r['seconds']}s)\n**On screen:** {r['on_screen']}\n\n**Caption:**\n\n{r['caption']} {r['hashtags']}\n")
    return "\n".join(out) + "\n"
