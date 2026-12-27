"""Actor actions for Engine 3: what the figure(s) do during each beat.

The writer names an action for every beat. Old batches have no action fields;
they still render because `plan_actors` falls back to a sensible action from
the beat's scene/args/sentence. A beat can name one to three actors, each with
its own action and label (for example three men on three bars).
"""
from __future__ import annotations

import re

# action name -> (short prompt description, search keywords)
ACTION_CATALOG: dict[str, tuple[str, tuple[str, ...]]] = {
    "pullup": ("pull-ups on an overhead bar, chin over the bar at the top", ("pull-up", "pull up", "pullup", "chin-up", "bar", "hang")),
    "climb": ("climbing steps or a ladder, lifting knees and arms", ("climb", "stairs", "ladder", "step", "higher", "rise up", "walk up")),
    "money": ("holding up coins or cash and showing them", ("money", "cash", "coin", "dollar", "rich", "wealth", "profit", "income", "earn", "pay", "bank", "save money", "price")),
    "save": ("putting a coin into a jar", ("save", "saving", "jar", "keep", "store", "deposit", "habit")),
    "leak": ("losing coins as they fall away", ("leak", "spend", "spending", "lost", "lose", "losing", "fees", "waste", "wasting", "drain", "snacks", "forgot")),
    "grow": ("arms sweeping up as money or bars grow", ("grow", "growth", "compound", "double", "triple", "more", "increase", "build", "future", "bamboo")),
    "count": ("pointing at a large counting number", ("count", "number", "percent", "one percent", "ten dollars", "days", "years", "times", "amount")),
    "think": ("hand to chin, thinking and looking up", ("think", "thought", "question", "why", "how", "wonder", "understand", "learn", "know", "secret", "truth")),
    "point": ("pointing at the message", ("point", "look", "here", "this", "that", "notice", "see", "clear", "key", "one thing")),
    "present": ("open arms presenting the idea", ("show", "present", "here is", "imagine", "picture", "plan", "idea", "main", "truth")),
    "walk": ("walking forward", ("walk", "path", "road", "move", "journey", "go", "leave", "start", "begin", "step")),
    "run": ("running fast", ("run", "race", "fast", "faster", "rush", "chase", "speed", "quick")),
    "jump": ("jumping up with arms raised", ("jump", "leap", "rise", "lift", "up", "rocket", "launch", "fly")),
    "celebrate": ("both arms up in victory", ("win", "winner", "success", "celebrate", "victory", "done", "thank", "proud", "best", "strong")),
    "push": ("pushing forward with both hands", ("push", "force", "effort", "work hard", "try", "fight", "pressure", "hold")),
    "stop": ("palm out, stopping and saying no", ("stop", "no", "never", "don't", "quit", "refuse", "avoid", "not", "enough", "limit")),
    "shrug": ("shrugging with hands out", ("shrug", "maybe", "unknown", "whatever", "normal", "everyone", "people", "most")),
    "write": ("writing or planning with one hand", ("write", "plan", "list", "note", "sign", "paper", "goal", "rule", "calendar")),
    "give": ("offering with open hands", ("give", "send", "share", "help", "friend", "offer", "gift")),
    "work": ("digging or working hard", ("work", "dig", "shovel", "job", "labour", "labor", "skill", "practice", "practise", "train")),
    "chop": ("swinging an arm down like an axe", ("chop", "cut", "axe", "break", "drop", "hit", "smash")),
    "cross": ("walking across a bridge with arms out", ("bridge", "across", "over", "cross", "gap", "between")),
    "hold": ("holding a bag or box close", ("hold", "keep", "bag", "box", "phone", "cup", "carry", "own")),
    "stand": ("standing calm and breathing", ("stand", "wait", "calm", "breathe", "quiet", "life", "time")),
}
ACTIONS = list(ACTION_CATALOG)

# Old batch fallback: scene type -> action.
SCENE_DEFAULT_ACTION: dict[str, str] = {
    "one": "stand", "two": "present", "circle_people": "present", "big": "present",
    "count": "count", "vs": "present", "bars": "grow", "dots": "count",
    "calendar": "write", "wave": "grow", "race": "run", "jar": "save",
    "leaky": "leak", "bridge": "cross", "stairs": "climb", "rocket": "jump",
    "axe": "chop", "bamboo": "grow", "shovels": "work",
}

POSE_ACTION: dict[str, str] = {
    "up": "celebrate", "point": "point", "hold": "money", "shrug": "shrug",
    "down": "stop", "both": "present", "stand": "stand",
}

PROP_ACTION: dict[str, str] = {
    "phone": "hold", "phonecheck": "hold", "cup": "hold", "bag": "hold",
    "box": "hold", "house": "present", "jar": "save",
}


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower()) + " "


def infer_action(scene: str | None, args: dict | None, sentence: str = "") -> str:
    """Choose the most likely action from the narration, scene and args."""
    args = args if isinstance(args, dict) else {}
    spoken = str(sentence or "")
    words = _words(spoken)
    best, best_score = "", 0
    for name, (_desc, keywords) in ACTION_CATALOG.items():
        score = 0
        for kw in keywords:
            if (" " + kw + " ") in words or kw in words:
                score += 2 if " " in kw else 1
        if name == "money" and any(w in words for w in (" coin ", " coins ", " cash ", " dollar ", " dollars ", " money ")):
            score += 2
        if name == "save" and any(w in words for w in (" save ", " saves ", " saving ", " saved ", " jar ", " keep ", " deposit ")):
            score += 4
        if name == "leak" and any(w in words for w in (" leak ", " leaks ", " spend ", " spending ", " lose ", " lost ", " waste ", " wasting ", " drain ")):
            score += 4
        if name == "pullup" and any(w in words for w in (" pull up ", " pull-up ", " pullups ", " bar ", " pull yourself ")):
            score += 3
        if score > best_score:
            best, best_score = name, score
    if best:
        return best
    pose = str(args.get("pose") or "").lower()
    if pose in POSE_ACTION:
        return POSE_ACTION[pose]
    prop = str(args.get("prop") or "").lower()
    if prop in PROP_ACTION:
        return PROP_ACTION[prop]
    if scene == "two":
        return POSE_ACTION.get(str(args.get("rpose") or "").lower()) or POSE_ACTION.get(str(args.get("lpose") or "").lower()) or "present"
    if scene:
        return SCENE_DEFAULT_ACTION.get(scene, "stand")
    return "stand"


def clean_action(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    key = raw.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "pull_up": "pullup", "pullups": "pullup", "chin_up": "pullup",
        "climbing": "climb", "stairs": "climb", "ladder": "climb",
        "saving": "save", "jar": "save", "leaking": "leak",
        "growing": "grow", "count_up": "count", "countup": "count",
        "thinking": "think", "pointing": "point", "showing": "present",
        "walking": "walk", "running": "run", "jumping": "jump",
        "win": "celebrate", "victory": "celebrate", "pushing": "push",
        "stopping": "stop", "shrugging": "shrug", "writing": "write",
        "giving": "give", "working": "work", "chopping": "chop",
        "crossing": "cross", "holding": "hold", "standing": "stand",
        "talk": "present", "talking": "present", "money_show": "money",
    }
    key = aliases.get(key, key)
    return key if key in ACTION_CATALOG else None


def _label(raw: object) -> str:
    text = re.sub(r"\s+", " ", str(raw or "").strip())
    return text[:18].upper()


def plan_actors(beat: dict) -> list[dict]:
    """Return 1-3 actors for one beat: [{'action': name, 'label': text}].

    Uses beat['actors'] when present (each action cleaned, invalid replaced by
    the beat action / inferred action), else beat['action'], else infers it
    from the old scene/args/sentence. At most three actors.
    """
    beat = beat if isinstance(beat, dict) else {}
    sentence = str(beat.get("sentence") or "")
    scene = beat.get("scene")
    args = beat.get("args") if isinstance(beat.get("args"), dict) else {}
    fallback = clean_action(beat.get("action")) or infer_action(scene, args, sentence)
    raw_actors = beat.get("actors")
    actors: list[dict] = []
    if isinstance(raw_actors, list):
        for item in raw_actors[:3]:
            if isinstance(item, str):
                action = clean_action(item) or fallback
                actors.append({"action": action, "label": ""})
            elif isinstance(item, dict):
                action = clean_action(item.get("action")) or fallback
                actors.append({"action": action, "label": _label(item.get("label"))})
            if len(actors) >= 3:
                break
    if not actors:
        actors = [{"action": fallback, "label": ""}]
    return actors[:3]


def normalize_actors(raw_actors: object, fallback: str) -> list[dict]:
    """Clean the writer's `actors` list for storage in a beat."""
    out: list[dict] = []
    if isinstance(raw_actors, list):
        for item in raw_actors[:3]:
            if isinstance(item, str):
                out.append({"action": clean_action(item) or fallback, "label": ""})
            elif isinstance(item, dict):
                out.append({"action": clean_action(item.get("action")) or fallback,
                            "label": _label(item.get("label"))})
            if len(out) >= 3:
                break
    return out


ACTION_PROMPT_CATALOG = "\n".join(f"- {name}: {desc}" for name, (desc, _kw) in ACTION_CATALOG.items())

WRITER_ACTION_RULES = (
    "ANIMATION (every beat must carry an action):\n"
    "- Every beat has \"action\": one name from the ACTIONS list. The figure on screen must DO what the sentence says.\n"
    "- Optional \"actors\": 1 to 3 objects [{\"action\": name, \"label\": \"SHORT ALL-CAPS\"}] when the beat needs more than one figure "
    "(for example three men on three bars labelled MOTIVATION, DISCIPLINE, OBSESSION). If actors is absent the beat has one figure.\n"
    "- Use \"pullup\" for pull-up beats; the figure hangs straight under an overhead bar and pulls its chin above the bar.\n"
    "- ACTIONS:\n" + ACTION_PROMPT_CATALOG + "\n"
)
