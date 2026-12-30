"""Clause-aware 2 to 4 word caption cues for the Engine 2 map Shorts.

Whisper gives word timings.  This module groups those words at clause and
phrase boundaries so that every cue is 2 to 4 words, the first cue always
starts at 0.0 with a complete opening thought, and no cue starts with a
leading comma, an orphan number or a dangling fragment.  Each cue also carries
the index of the keyword to draw in the accent colour.
"""
from __future__ import annotations

import re

TERMINAL = (".", "!", "?", "…")
CLAUSE_END = (",", ";", ":", "—", "–")
LEADING_STRIP = ",;:—–\"'“”‘’"
TRAILING_STRIP = ",;:—–"
BREAK_BEFORE = frozenset({
    "and", "but", "or", "so", "because", "which", "that", "when", "while",
    "if", "though", "although", "as", "then", "yet", "for", "where", "who",
    "after", "before", "until", "since",
})
PREPOSITIONS = frozenset({
    "on", "in", "at", "for", "from", "with", "by", "of", "to", "into", "over",
    "under", "about", "after", "before", "between", "through", "upon", "across",
    "along", "around", "without", "within", "near", "beside", "behind", "during",
})
GOOD_START = BREAK_BEFORE | PREPOSITIONS
STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from",
    "has", "have", "he", "her", "his", "in", "into", "is", "it", "its", "of",
    "on", "or", "she", "so", "that", "the", "their", "them", "then", "there",
    "these", "they", "this", "those", "to", "was", "were", "with", "you",
    "your", "not", "no", "only", "very", "just", "than", "when", "what",
    "which", "who", "will", "would", "can", "could", "about", "over", "more",
})
NUMBER_WORDS = frozenset({
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty",
    "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million",
    "billion", "half", "quarter", "third", "first", "second",
})
# Never end a cue on a weak function word ("...was", "...on") when it can
# move to the next phrase instead.
WEAK_END = frozenset({
    "the", "a", "an", "of", "to", "in", "on", "at", "by", "for", "from",
    "with", "and", "or", "but", "that", "this", "its", "his", "her", "their",
    "was", "were", "is", "are", "been", "being", "has", "had", "have", "will",
    "would", "can", "could", "should", "since", "during", "as", "than", "into",
    "over", "under", "about", "whose", "which", "while", "when",
})


def _has_terminal(raw: str) -> bool:
    return raw.rstrip("\"'”’)]").endswith(TERMINAL)


def _has_clause_break(raw: str) -> bool:
    return raw.rstrip("\"'”’)]").endswith(CLAUSE_END)


def display_word(raw: str) -> str:
    """Caption text for one whisper token: no leading comma or stray quotes."""
    word = raw.strip().lstrip("\"“”‘’").lstrip(LEADING_STRIP).rstrip(TRAILING_STRIP)
    word = word.strip()
    if not re.search(r"\w", word, flags=re.UNICODE):
        return ""
    return word


def accent_index(words: list[str]) -> int:
    """Pick the word to highlight: the strongest content word, numbers first."""
    best_index, best_score = 0, -100
    for index, word in enumerate(words):
        bare = re.sub(r"[^\w'-]", "", word, flags=re.UNICODE).strip("'-").casefold()
        if not bare:
            continue
        score = len(bare)
        if re.search(r"\d", bare):
            score += 4
        elif bare in NUMBER_WORDS:
            score += 2
        if bare in STOPWORDS:
            score -= 8
        if score > best_score:
            best_index, best_score = index, score
    return best_index


def _norm_token(word: str) -> str:
    return re.sub(r"[^\w'-]", "", word, flags=re.UNICODE).strip("'-").casefold()


def _weight(items: list[dict]) -> int:
    """Number of displayed words (an atomic phrase like "1.2 km" counts as two)."""
    return sum(len(token["words"].split()) for token in items)


def _split_clause(clause: list[dict]) -> list[list[dict]]:
    """Split one clause into 2-4 displayed-word phrases, choosing the cleanest boundary."""
    length = len(clause)
    total = _weight(clause)
    if length <= 1 or (length <= 4 and total <= 4):
        return [clause]
    best_k, best_score = None, -1e9
    for k in range(1, length):
        left_weight = _weight(clause[:k])
        right_weight = total - left_weight
        score = -abs(left_weight - 3) * 0.4
        if left_weight > 4:
            score -= 12
        if left_weight < 2:
            score -= 2
        if right_weight < 1:
            score -= 12
        previous, following = clause[k - 1], clause[k]
        if previous["terminal"] or previous["clause"]:
            score += 4
        if _norm_token(previous["words"]) in WEAK_END:
            score -= 5
        if _norm_token(following["words"]) in GOOD_START:
            score += 3
        if score > best_score:
            best_k, best_score = k, score
    if best_k is None:
        best_k = min(4, length - 1)
    return _split_clause(clause[:best_k]) + _split_clause(clause[best_k:])


def _group_tokens(tokens: list[dict]) -> list[list[dict]]:
    # 1. Cut at sentence ends, clause punctuation and strong conjunctions.
    clauses: list[list[dict]] = []
    current: list[dict] = []
    for token in tokens:
        if current and len(current) >= 2 and _norm_token(token["words"]) in BREAK_BEFORE:
            clauses.append(current)
            current = []
        current.append(token)
        if (token["terminal"] or token["clause"]) and len(current) >= 2:
            clauses.append(current)
            current = []
    if current:
        clauses.append(current)
    # 2. No one-word clause; join it with its neighbour (still keeping <= 4 words).
    merged: list[list[dict]] = []
    for clause in clauses:
        if _weight(clause) == 1 and merged:
            if _weight(merged[-1]) < 4:
                merged[-1].extend(clause)
            elif _weight(clause) + 1 <= 4:
                moved = merged[-1].pop()
                merged.append([moved, *clause])
            else:
                merged[-1].extend(clause)
        else:
            merged.append(list(clause))
    if merged and _weight(merged[0]) == 1 and len(merged) > 1 and _weight(merged[1]) <= 3:
        merged[0].extend(merged.pop(1))
    # 3. Split long clauses at the best phrase boundary into 2-4 word cues.
    cues: list[list[dict]] = []
    for clause in merged:
        cues.extend(_split_clause(clause))
    return [cue for cue in cues if cue]


UNIT_WORDS = frozenset({
    "km", "km2", "km\u00b2", "kilometre", "kilometres", "kilometer", "kilometers",
    "m", "metre", "metres", "meter", "meters", "cm", "mm", "mi", "mile", "miles",
    "ft", "feet", "inch", "inches", "kg", "g", "ha", "hectare", "hectares",
    "percent", "pct", "\u00b0", "degrees",
})
_QUOTES = "\"\u201c\u201d\u2018\u2019"


def _strip_wrap(raw: str) -> str:
    return raw.strip().strip(_QUOTES).strip()


def _merge_atomic_raw(word_timings: list[dict]) -> list[dict]:
    """Merge split numbers (56 , 583), decimals/percent and number+unit phrases."""
    items: list[dict] = []
    for item in word_timings:
        raw = str(item.get("word") or "").strip()
        if not raw:
            continue
        try:
            start = max(0.0, float(item.get("start", 0.0)))
            end = max(start, float(item.get("end", start)))
        except (TypeError, ValueError):
            continue
        items.append({"word": raw, "start": start, "end": end})
    merged: list[dict] = []
    index = 0
    while index < len(items):
        raw = items[index]["word"]
        core = _strip_wrap(raw)
        if not re.search(r"\d", core):
            merged.append(dict(items[index]))
            index += 1
            continue
        text = core
        end = items[index]["end"]
        cursor = index + 1
        while cursor < len(items):
            nxt = _strip_wrap(items[cursor]["word"])
            # "56" "," "583" or "56," "583"
            if nxt in {",", ".", "\u060c"} and cursor + 1 < len(items):
                after = _strip_wrap(items[cursor + 1]["word"])
                if re.fullmatch(r"\d+", after) and text[-1:].isdigit():
                    text += nxt + after
                    end = items[cursor + 1]["end"]
                    cursor += 2
                    continue
            if text[-1:] in {",", "."} and re.fullmatch(r"\d+", nxt):
                text += nxt
                end = items[cursor]["end"]
                cursor += 1
                continue
            # Whisper can return the comma or decimal point glued to the
            # second half: "2" ",060" or "1" ".2".
            if text[-1:].isdigit() and re.fullmatch(r"[,.\u060c]\d+", nxt):
                text += nxt
                end = items[cursor]["end"]
                cursor += 1
                continue
            # "67" "%" or "67%"
            if nxt in {"%", "\uff05"} and text[-1:].isdigit():
                text += "%"
                end = items[cursor]["end"]
                cursor += 1
                continue
            # "1.2" "km" or "4,180" "km\u00b2" or "67%" "..."
            if text[-1:].isdigit() or text.endswith("%"):
                unit = nxt.rstrip(",.;:!?")
                if unit.casefold() in UNIT_WORDS:
                    text += " " + nxt
                    end = items[cursor]["end"]
                    cursor += 1
                    continue
            break
        merged.append({"word": text, "start": items[index]["start"], "end": end})
        index = cursor
    return merged


def build_captions(word_timings: list[dict], duration: float) -> list[list]:
    """Return [start, end, text, accent_word_index] cues for the whole film."""
    tokens: list[dict] = []
    for item in _merge_atomic_raw(word_timings):
        raw = str(item.get("word") or "").strip()
        if not raw:
            continue
        terminal = _has_terminal(raw)
        clause = _has_clause_break(raw) or terminal
        disp = display_word(raw)
        if not disp:
            if tokens:
                tokens[-1]["terminal"] = tokens[-1]["terminal"] or terminal
                tokens[-1]["clause"] = tokens[-1]["clause"] or clause
            continue
        try:
            start = max(0.0, float(item.get("start", 0.0)))
            end = max(start, float(item.get("end", start)))
        except (TypeError, ValueError):
            continue
        tokens.append({
            "words": disp, "start": start, "end": end,
            "terminal": terminal, "clause": clause,
        })
    if not tokens:
        return []
    groups = _group_tokens(tokens)
    captions: list[list] = []
    for index, group in enumerate(groups):
        words = [token["words"] for token in group]
        start = 0.0 if index == 0 else group[0]["start"]
        end = group[-1]["end"]
        captions.append([round(min(start, duration), 3), round(min(end, duration), 3),
                         " ".join(words), accent_index(words)])
    # Hold each cue until the next one starts so there is no flicker gap.
    for i, cue in enumerate(captions):
        if i + 1 < len(captions):
            if cue[1] < captions[i + 1][0]:
                cue[1] = captions[i + 1][0]
        elif cue[1] < duration:
            cue[1] = round(duration, 3)
        if i == 0:
            cue[0] = 0.0
        if cue[1] <= cue[0]:
            cue[1] = round(min(duration, cue[0] + 0.35), 3)
    return captions
