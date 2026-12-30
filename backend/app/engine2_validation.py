"""Pure validation checks for Engine 2 scripts.

ENTITY_ACCURACY: proper nouns in the narration must use the canonical spelling
shown in the source article, and country labels must be canonical names that
the source article names.

SINGLE_ARC: every sentence must stay connected to the one core mystery.  A
sentence is linked when it shares a key term with the topic or the opening or
closing line, shares a key term with another sentence, or its source_quote sits
next to another linked quote in the article.  A sentence with no link is a
trivia detour.

This module uses only the standard library so the render checks can import it
without the API server dependencies.
"""
from __future__ import annotations

import re
import unicodedata

_WORD = re.compile(r"[A-Za-z\u00c0-\u024f][\w'\u2019]*(?:[.-][A-Za-z0-9\u00c0-\u024f][\w'\u2019]*)*", re.UNICODE)
_CONTENT_WORD = re.compile(r"[A-Za-z][\w'\u2019-]*", re.UNICODE)

# Words that can start an English sentence without being a proper noun.
_SENTENCE_STARTERS = frozenset({
    "a", "an", "and", "another", "any", "as", "at", "because", "before", "both", "but",
    "by", "despite", "during", "each", "either", "even", "every", "few", "finally", "first",
    "for", "from", "he", "her", "here", "his", "how", "however", "i", "if", "in", "inside",
    "into", "it", "its", "last", "less", "many", "more", "most", "my", "near", "neither",
    "next", "no", "not", "now", "of", "on", "once", "one", "only", "or", "other", "our",
    "outside", "over", "second", "she", "since", "so", "some", "such", "than", "that", "the",
    "their", "then", "there", "these", "they", "this", "those", "though", "three", "through",
    "to", "today", "two", "under", "until", "up", "we", "what", "when", "where", "which",
    "while", "who", "whose", "why", "with", "without", "yet", "you", "your", "four", "five",
    "six", "seven", "eight", "nine", "ten", "still", "across", "along", "around", "between",
    "after", "almost", "although", "always", "among", "behind", "below", "beside", "beyond",
    "down", "four", "half", "like", "many", "much", "never", "often", "perhaps", "rather",
    "several", "soon", "toward", "towards", "twice", "within",
})

_STOPWORDS = frozenset({
    "about", "after", "again", "against", "also", "among", "because", "been", "before", "being",
    "between", "both", "could", "does", "doing", "down", "during", "each", "from", "further",
    "have", "having", "here", "into", "itself", "just", "more", "most", "only", "other", "over",
    "same", "should", "some", "such", "than", "that", "their", "them", "then", "there", "these",
    "they", "this", "those", "through", "under", "until", "very", "were", "what", "when", "where",
    "which", "while", "with", "would", "your", "still", "also", "even", "only", "just", "both",
    "many", "much", "every", "each", "another", "other", "others", "within", "without", "across",
    "along", "around", "beside", "behind", "above", "below", "near", "over", "under", "again",
    "then", "once", "here", "there", "when", "where", "while", "after", "before", "during",
    "since", "until", "because", "though", "although", "however", "therefore", "instead",
})


def _accent_fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _source_index(source_text: str, source_title: str = "") -> tuple[dict[str, set[str]], dict[str, set[str]], set[str]]:
    """Return exact-casefold, accent-fold and lowercase-word indexes of the source."""
    tokens = _WORD.findall((source_title or "") + " " + (source_text or ""))
    by_fold: dict[str, set[str]] = {}
    by_accent: dict[str, set[str]] = {}
    lower_words: set[str] = set()
    for token in tokens:
        by_fold.setdefault(token.casefold(), set()).add(token)
        by_accent.setdefault(_accent_fold(token), set()).add(token)
        if token.islower():
            lower_words.add(token.casefold())
    return by_fold, by_accent, lower_words


def _text_proper_nouns(text: str) -> list[str]:
    """Capitalised tokens in a draft sentence, with sentence-start filtering done by caller."""
    return [match.group(0) for match in _WORD.finditer(text) if match.group(0)[:1].isupper()]


def _proper_noun_problems(text: str, by_fold: dict[str, set[str]], by_accent: dict[str, set[str]],
                          lower_words: set[str], label: str, headline: bool = False) -> list[str]:
    problems: list[str] = []
    seen: set[str] = set()
    matches = list(_WORD.finditer(text))
    for position, match in enumerate(matches):
        token = match.group(0)
        if not token[:1].isupper():
            continue
        key = token.casefold()
        accent_key = _accent_fold(token)
        canonical = by_fold.get(key) or by_accent.get(accent_key)
        if canonical is None and len(key) >= 4 and any(
            source_key.startswith(key) for source_key in by_fold
        ):
            continue  # related form in the source, e.g. India / Indian
        if headline and position == 0:
            continue
        if position == 0:
            # A sentence-initial capital can be an ordinary word ("The", "Farmers")
            # or a real proper noun ("Kandy").  Only skip it when the source uses
            # the same word in lowercase or it is a normal sentence starter.
            if canonical is None:
                if key in _SENTENCE_STARTERS or key in lower_words:
                    continue
                problems.append(f'{label}: proper noun "{token}" is not in the SOURCE article.')
                continue
            if token in canonical:
                continue
            if key in lower_words or key in _SENTENCE_STARTERS:
                continue
        if canonical is None:
            if token in seen:
                continue
            seen.add(token)
            problems.append(f'{label}: proper noun "{token}" is not in the SOURCE article.')
        elif token not in canonical:
            if token in seen:
                continue
            seen.add(token)
            spelling = sorted(canonical)[0]
            problems.append(
                f'{label}: proper noun "{token}" does not match the canonical source spelling "{spelling}".'
            )
    return problems


def entity_accuracy_problems(draft: dict, source_text: str, source_title: str = "",
                             topic_title: str = "", countries: set[str] | frozenset[str] | None = None) -> list[str]:
    """Proper nouns must match source spelling; country labels must match the source."""
    problems: list[str] = []
    sentences = draft.get("sentences")
    if not isinstance(sentences, list):
        return problems
    by_fold, by_accent, lower_words = _source_index(source_text, source_title)
    corpus_fold = _accent_fold((source_title or "") + " " + (source_text or ""))
    allowed_countries = set(countries) if countries is not None else None
    for index, item in enumerate(sentences, start=1):
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            problems.extend(_proper_noun_problems(text.strip(), by_fold, by_accent, lower_words, f"Sentence {index}"))
        title = item.get("title")
        if isinstance(title, str) and title.strip():
            problems.extend(_proper_noun_problems(title.strip(), by_fold, by_accent, lower_words, f"Sentence {index} headline", headline=True))
        country = item.get("country")
        if isinstance(country, str) and country.strip():
            clean = country.strip()
            if allowed_countries is not None and clean not in allowed_countries:
                problems.append(f'Sentence {index}: country label "{clean}" is not a canonical country name.')
            elif _accent_fold(clean) not in corpus_fold:
                problems.append(
                    f'Sentence {index}: country label "{clean}" does not match the article/source metadata.'
                )
    return problems


def _stem(word: str) -> str:
    word = word.casefold().strip("'\u2019-")
    if len(word) > 5 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 5 and word.endswith(("ing", "ed")):
        word = word[:-3] if word.endswith("ing") else word[:-2]
    elif len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return word


def _content_stems(text: str) -> set[str]:
    stems: set[str] = set()
    for match in _CONTENT_WORD.finditer(text or ""):
        word = match.group(0).casefold()
        if len(word) < 4 or word in _STOPWORDS:
            continue
        stems.add(_stem(word))
    return stems


def _quote_span(quote: object, source_plain: str) -> tuple[int, int] | None:
    if not isinstance(quote, str) or not quote.strip():
        return None
    needle = " ".join(_accent_fold(quote).split()).strip(" .,;:!?\"'")
    if not needle:
        return None
    haystack = " ".join(source_plain.split())
    start = haystack.find(needle)
    if start < 0:
        # Retry without punctuation on both sides.
        plain_hay = " ".join(re.sub(r"[^a-z0-9\s]", " ", source_plain).split())
        plain_needle = " ".join(re.sub(r"[^a-z0-9\s]", " ", needle).split())
        if not plain_needle:
            return None
        plain_start = plain_hay.find(plain_needle)
        if plain_start < 0:
            return None
        return plain_start, plain_start + len(plain_needle)
    return start, start + len(needle)


def single_arc_problems(draft: dict, source_text: str, source_title: str = "",
                        topic_title: str = "", quote_gap: int = 24) -> list[str]:
    """Return one problem per sentence that drifts away from the core mystery."""
    sentences = draft.get("sentences")
    if not isinstance(sentences, list) or not sentences:
        return []
    valid = [item for item in sentences if isinstance(item, dict)]
    if len(valid) < 2:
        return []
    texts = [str(item.get("text") or "") for item in valid]
    titles = [str(item.get("title") or "") for item in valid]
    content = [_content_stems(texts[i]) for i in range(len(valid))]
    core = _content_stems(" ".join([topic_title or "", source_title or "", texts[0], texts[-1]]))
    source_plain = " ".join(_accent_fold((source_title or "") + " " + (source_text or "")).split())
    spans = [_quote_span(item.get("source_quote"), source_plain) for item in valid]

    linked_to_core = [bool(content[i] & core) for i in range(len(valid))]
    # A quote that sits in a source sentence about the core topic is on-topic,
    # even when the narration sentence uses different words.
    for i, span in enumerate(spans):
        if linked_to_core[i] or span is None:
            continue
        start, end = span
        left = max(source_plain.rfind(mark, 0, start) for mark in (".", "!", "?", "\n")) + 1
        right_candidates = [pos for mark in (".", "!", "?", "\n")
                            if (pos := source_plain.find(mark, end)) >= 0]
        right = min(right_candidates) + 1 if right_candidates else len(source_plain)
        if _content_stems(source_plain[left:right]) & core:
            linked_to_core[i] = True
    # Source-quote passages that sit together in one article sentence are one beat.
    adjacency: list[list[int]] = [[] for _ in valid]
    for i in range(len(valid)):
        for j in range(i + 1, len(valid)):
            if content[i] & content[j]:
                adjacency[i].append(j)
                adjacency[j].append(i)
            elif spans[i] is not None and spans[j] is not None:
                gap = max(spans[i][0], spans[j][0]) - min(spans[i][1], spans[j][1])
                if gap <= quote_gap:
                    adjacency[i].append(j)
                    adjacency[j].append(i)

    reachable = set(index for index, linked in enumerate(linked_to_core) if linked)
    frontier = list(reachable)
    while frontier:
        current = frontier.pop()
        for neighbour in adjacency[current]:
            if neighbour not in reachable:
                reachable.add(neighbour)
                frontier.append(neighbour)
    if not reachable:
        return ["The script is not tied to one core mystery: no sentence shares a key term with the topic."]
    problems: list[str] = []
    for index in range(len(valid)):
        if index not in reachable:
            problems.append(
                f"Sentence {index + 1} is an unlinked trivia detour: it does not connect to the core mystery or the other beats."
            )
    return problems
