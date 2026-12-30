import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app import engine2_generate as gen
from app import engine2_validation as validation

ROOT = Path(__file__).resolve().parents[1]
MAP_STUDIO = ROOT / "map-studio"


def _sentence(text, quote, title="Why does this border stay hidden?"):
    return {"text": text, "source_quote": quote, "title": title, "center": "Nigeria", "scale": "region",
            "country": None, "labels": [], "arrow_from": None, "arrow_to": None}


ENTITY_SOURCE = (
    "Bir Tawil is a small disputed territory between Egypt and Sudan. "
    "The Egyptian administration holds the area north of the border, while Sudan claims the land to the south. "
    "The territory covers about 2,060 square kilometres of dry desert."
)


def entity_draft(text=None, country=None, title=None):
    first = _sentence(
        text or "Bir Tawil sits between Egypt and Sudan, yet neither country claims it.",
        "Bir Tawil is a small disputed territory between Egypt and Sudan",
        title or "Why nobody claims Bir Tawil",
    )
    first["country"] = country
    rest = [
        _sentence("The Egyptian administration holds the area north of the border.", "The Egyptian administration holds the area north of the border"),
        _sentence("Sudan claims the land to the south of this dry desert.", "Sudan claims the land to the south"),
        _sentence("The territory covers about two thousand square kilometres of dry desert.", "The territory covers about 2,060 square kilometres of dry desert"),
        _sentence("So Bir Tawil stays a border that neither country claims.", "Bir Tawil is a small disputed territory between Egypt and Sudan"),
    ]
    return {"sentences": [first, *rest], "youtube": {"title": "Bir Tawil: the border nobody claims", "description": "A desert territory between Egypt and Sudan.", "hashtags": ["BirTawil"], "tags": ["Bir Tawil"]}}


def arc_draft(trivia=False):
    middle = _sentence(
        "The national football team plays in a large modern stadium every Friday.",
        "The national football team plays its home matches in a large modern stadium every Friday",
    ) if trivia else _sentence(
        "The dry desert border covers only a small area where almost nobody lives.",
        "The area covers about 2,060 square kilometres, and almost nobody lives there",
    )
    return {"sentences": [
        _sentence("Bir Tawil sits between Egypt and Sudan, yet neither country claims the desert.",
                  "Bir Tawil is a small disputed territory between Egypt and Sudan", "Why nobody claims Bir Tawil"),
        middle,
        _sentence("So Bir Tawil stays a desert border that nobody claims.",
                  "Bir Tawil is a small disputed territory between Egypt and Sudan", "Why nobody claims Bir Tawil"),
    ]}


ARC_SOURCE = ENTITY_SOURCE + " The national football team plays its home matches in a large modern stadium every Friday."


def test_entity_accuracy_rejects_misspelled_proper_nouns_and_wrong_country():
    problems = gen.check_draft(entity_draft("Bir Tawill sits between Egipt and Sudan, yet neither country claims it.", country="Suddan"),
                               ENTITY_SOURCE, "Bir Tawil", "Bir Tawil")
    joined = " | ".join(problems)
    assert "Tawill" in joined and "Egipt" in joined and "Suddan" in joined
    good_problems = gen.check_draft(entity_draft(), ENTITY_SOURCE, "Bir Tawil", "Bir Tawil")
    assert not [p for p in good_problems if "proper noun" in p or "country label" in p]


def test_entity_accuracy_matches_canonical_accent_spelling():
    source = "The Bodélé Depression is a desert basin in Chad."
    draft = {"sentences": [_sentence("The Bodele Depression is a desert basin in Chad.", "The Bodélé Depression is a desert basin in Chad")]}
    problems = validation.entity_accuracy_problems(draft, source, "Bodélé Depression", "Bodélé Depression", {"Chad"})
    assert any("Bodélé" in problem for problem in problems)


def test_entity_accuracy_country_label_must_be_in_source_metadata():
    source = "A long river lies between several countries."
    item = _sentence("This river lies partly in Mali.", None)
    item["country"] = "Mali"
    draft = {"sentences": [item]}
    problems = validation.entity_accuracy_problems(draft, source, "River", "River", {"Mali"})
    assert any("country label" in problem for problem in problems)


def test_single_arc_rejects_unlinked_trivia_detour():
    problems = validation.single_arc_problems(arc_draft(trivia=True), ARC_SOURCE, "Bir Tawil", "Bir Tawil")
    assert any("trivia detour" in problem and "Sentence 2" in problem for problem in problems)
    assert not validation.single_arc_problems(arc_draft(), ARC_SOURCE, "Bir Tawil", "Bir Tawil")


def test_render_regression_fixture_catches_all_render_checks_on_bad_spec():
    script = MAP_STUDIO / "regression_checks.py"
    fixture = MAP_STUDIO / "regression-fixture.json"
    # The check runner itself must pass on the patched scene planner and caption chunker.
    result = subprocess.run([sys.executable, str(script), "--spec", str(fixture)],
                            cwd=MAP_STUDIO, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in ("HEADER_RESET", "TOKEN_ATOMICITY", "SAFE_BOUNDS", "ENTITY_ACCURACY", "SINGLE_ARC"):
        assert f"{name}=PASS" in result.stdout


def test_header_reset_check_fails_for_overlapping_header_windows():
    sys.path.insert(0, str(MAP_STUDIO))
    import regression_checks
    film = {
        "duration": 6, "size": [1080, 1920], "camera": [], "safeArea": {"left": 72, "right": 1008, "top": 173, "bottom": 1498},
        "layers": [
            {"type": "title", "text": "First hook", "x": 0.5, "y": 0.245, "in": 0, "out": 3},
            {"type": "title", "text": "Second hook", "x": 0.5, "y": 0.245, "in": 3, "out": 6},
        ],
    }
    passed, failures = regression_checks.check_header_reset(film)
    assert not passed and failures
    film["layers"][0]["out"] = 3 - 0.35
    film["headerFade"] = 0.35
    passed, failures = regression_checks.check_header_reset(film)
    assert passed and not failures


def test_token_atomicity_check_fails_when_number_or_unit_splits():
    sys.path.insert(0, str(MAP_STUDIO))
    import regression_checks
    words = regression_checks._timed_words("The area is 56 , 583 km at 1.2 km and 67 % today .")
    broken = [[0.0, 0.5, "The area is 56", 2], [0.5, 1.0, ", 583 km at 1.2", 2],
              [1.0, 1.5, "km and 67", 3], [1.5, 2.0, "% today", 0]]
    passed, failures = regression_checks.check_token_atomicity(words, broken)
    assert not passed and failures
    from caption_chunks import build_captions
    duration = round(words[-1]["end"] + 0.12, 3)
    passed, failures = regression_checks.check_token_atomicity(words, build_captions(words, duration))
    assert passed, failures


def test_safe_bounds_check_catches_edge_label_and_wide_caption():
    sys.path.insert(0, str(MAP_STUDIO))
    import regression_checks
    film = {
        "duration": 4, "size": [1080, 1920], "captionSize": 54, "captionY": 0.68,
        "camera": [{"t": 0, "lon": 33.5, "lat": 22, "span": 20, "rot": 0}, {"t": 4, "lon": 33.5, "lat": 22, "span": 20, "rot": 0}],
        "layers": [{"type": "label", "text": "Edge of the desert map boundary", "lon": 42, "lat": 22, "size": 38, "in": 0, "out": 4}],
    }
    wide = [[0.0, 4.0, "Incomprehensible paleogeographic reconstructions dramatically reappeared unexpectedly", 0]]
    passed, failures = regression_checks.check_safe_bounds(film, wide)
    assert not passed and failures
    film["safeArea"] = {"left": 72, "right": 1008, "top": 173, "bottom": 1498}
    film["layers"][0]["lon"] = 33.5
    film["layers"][0]["text"] = "Bir Tawil"
    passed, failures = regression_checks.check_safe_bounds(film, [[0.0, 4.0, "Bir Tawil is a dry border", 0]])
    assert passed, failures
