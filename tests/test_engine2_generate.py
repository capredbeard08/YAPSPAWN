import copy
import json

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app import engine2_generate as gen
from app.config import settings
from app.db import get_session
from app.engine2 import validate_spec
from app.security import require_app_token

SOURCE = (
    "The Niger River is the main river of West Africa, extending about 4,180 km (2,600 mi). "
    "Its source is in the Guinea Highlands in south-eastern Guinea near the Sierra Leone border. "
    "It runs in a crescent through Mali, Niger, on the border with Benin and then through Nigeria, "
    "discharging through a massive delta, the Niger Delta, into the Gulf of Guinea in the Atlantic Ocean. "
    "The Niger is the third-longest river in Africa, exceeded only by the Nile and the Congo. "
    "The Niger's source is 240 km (150 mi) inland from the Atlantic Ocean, but the river runs in a 4,180 km arc, "
    "taking a path first northeast and then southeast before reaching the Gulf of Guinea. "
    "Its tributaries include the Benue River, and the delta is one of the largest wetlands in the world."
)

PLACES = {
    "Niger River": (-4.0, 11.0), "Guinea Highlands": (-10.7, 9.1), "Mali": (-2.0, 17.0),
    "Niger": (8.0, 17.0), "Nigeria": (8.0, 9.6), "Niger Delta": (6.2, 4.8), "Gulf of Guinea": (0.0, 3.0),
}


def sentence(text, quote, center, **extra):
    base = {"text": text, "source_quote": quote, "title": "Why this river runs the wrong way", "center": center, "scale": "region",
            "country": None, "labels": [], "arrow_from": None, "arrow_to": None}
    base.update(extra)
    return base


def good_draft():
    return {
        "sentences": [
            sentence("The River Niger begins in the highlands of Guinea, only a short distance from the Atlantic Ocean.",
                     "The Niger's source is 240 km (150 mi) inland from the Atlantic Ocean", "Guinea Highlands", country="Guinea"),
            sentence("Yet instead of flowing to the sea, it sets off on a great arc through the heart of West Africa.",
                     "taking a path first northeast and then southeast before reaching the Gulf of Guinea", "Niger River",
                     scale="wide", title="It runs away from the ocean"),
            sentence("It crosses Mali, then Niger, then runs along the border with Benin and on through Nigeria.",
                     "It runs in a crescent through Mali, Niger, on the border with Benin and then through Nigeria", "Mali",
                     country="Mali", arrow_from="Guinea Highlands", arrow_to="Niger Delta", labels=["Mali", "Atlantis"],
                     title="Three countries trap a giant river"),
            sentence("Along the way it becomes the third longest river in Africa, behind only the Nile and the Congo.",
                     "The Niger is the third-longest river in Africa, exceeded only by the Nile and the Congo", "Niger", country="Niger",
                     title="Only the Nile and Congo beat it"),
            sentence("Finally it spreads out through a massive delta and reaches the Gulf of Guinea.",
                     "discharging through a massive delta, the Niger Delta, into the Gulf of Guinea", "Niger Delta", scale="close",
                     title="Nothing prepares you for this delta"),
            sentence("A river born beside one ocean, that travelled thousands of kilometres to find it.", None, "Gulf of Guinea", scale="global"),
        ],
        "youtube": {"title": "The River Niger: Born Beside the Sea, It Runs Away", "description": "A river that starts close to the ocean takes a huge detour. Here is why.",
                    "hashtags": ["RiverNiger", "Africa", "#maps"], "tags": ["River Niger", "West Africa"]},
    }


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeSession:
    async def rollback(self): pass
    async def commit(self): pass


def wiki_handler(source=SOURCE, titles_known=None, point=(-10.0, 9.0)):
    known = titles_known if titles_known is not None else PLACES

    def handler(request):
        q = dict(request.url.params)
        if q.get("action") == "opensearch":
            return httpx.Response(200, json=[q["search"], ["Niger River"], [], []])
        if "extracts" in q.get("prop", ""):
            if q["titles"].startswith("Missing"):
                return httpx.Response(200, json={"query": {"pages": [{"title": q["titles"], "missing": True}]}})
            page = {"pageid": 1, "title": "Niger River", "extract": source}
            if point is not None:
                page["coordinates"] = [{"lat": point[1], "lon": point[0], "primary": True}]
            return httpx.Response(200, json={"query": {"redirects": [{"from": q["titles"], "to": "Niger River"}], "pages": [page]}})
        pages = []
        for title in q["titles"].split("|"):
            if title in known:
                lon, lat = known[title]
                pages.append({"pageid": 2, "title": title, "coordinates": [{"lat": lat, "lon": lon, "primary": True}]})
            else:
                pages.append({"title": title, "missing": True})
        return httpx.Response(200, json={"query": {"pages": pages}})

    return handler


def topic_wiki_handler(title, source, places, point=None):
    """A wiki mock for one article with its own source text and place coordinates."""
    def handler(request):
        q = dict(request.url.params)
        if q.get("action") == "opensearch":
            return httpx.Response(200, json=[q["search"], [title], [], []])
        if "extracts" in q.get("prop", ""):
            page = {"pageid": 1, "title": title, "extract": source}
            if point is not None:
                page["coordinates"] = [{"lat": point[1], "lon": point[0], "primary": True}]
            return httpx.Response(200, json={"query": {"pages": [page]}})
        pages = []
        for name in q["titles"].split("|"):
            if name in places:
                lon, lat = places[name]
                pages.append({"pageid": 2, "title": name, "coordinates": [{"lat": lat, "lon": lon, "primary": True}]})
            else:
                pages.append({"title": name, "missing": True})
        return httpx.Response(200, json={"query": {"pages": pages}})

    return handler


class Groq:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        answer = self.answers.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})


class Gemini:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append({"url": str(request.url), "headers": dict(request.headers), "body": body})
        answer = self.answers.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]})


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "gsk-test")
    monkeypatch.setattr(settings, "groq_model", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "groq_fallback_model", "openai/gpt-oss-20b")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "gemini_model", "gemini-helium")
    monkeypatch.setattr(settings, "gemini_base_url", "https://generativelanguage.googleapis.com/v1beta")
    monkeypatch.setattr(settings, "cerebras_api_key", "")
    monkeypatch.setattr(settings, "cerebras_model", "gpt-oss-120b")
    used = set()

    async def used_keys(session): return set(used)
    async def mark_used(session, key, title): used.add(key)
    async def reset_used(session): used.clear()
    async def no_sleep(_): return None

    monkeypatch.setattr(gen, "_used_keys", used_keys)
    monkeypatch.setattr(gen, "_mark_used", mark_used)
    monkeypatch.setattr(gen, "_reset_used", reset_used)
    monkeypatch.setattr(gen, "_sleep", no_sleep)
    monkeypatch.setattr(gen, "TOPICS", ["Niger River"])
    monkeypatch.setattr(gen, "_WIKI_TRANSPORT", httpx.MockTransport(wiki_handler()))
    yield used
    gen._WIKI_TRANSPORT = None
    gen._GROQ_TRANSPORT = None
    gen._GEMINI_TRANSPORT = None
    gen._CEREBRAS_TRANSPORT = None


def groq(*answers):
    mock = Groq(*answers)
    gen._GROQ_TRANSPORT = httpx.MockTransport(mock)
    return mock


def gemini(*answers):
    mock = Gemini(*answers)
    gen._GEMINI_TRANSPORT = httpx.MockTransport(mock)
    return mock


def cerebras(*answers):
    mock = Groq(*answers)
    gen._CEREBRAS_TRANSPORT = httpx.MockTransport(mock)
    return mock


async def run(topic=None):
    return await gen.generate(FakeSession(), topic)


@pytest.mark.anyio
async def test_happy_path_builds_a_valid_placed_spec(setup):
    mock = groq(good_draft())
    result = await run()
    spec = result["spec"]
    validate_spec(spec)  # the render endpoint will accept it as is
    scenes = spec["scene_plan"]["scenes"]
    assert len(scenes) == 6 and spec["narration"] == " ".join(s["narration_excerpt"] for s in scenes)
    assert scenes[0]["focus"] == {"lon": -10.7, "lat": 9.1, "span": 32.0} and scenes[0]["country"] == "Guinea"
    assert scenes[1]["focus"]["span"] == 70.0 and scenes[4]["focus"]["span"] == 14.0
    assert scenes[2]["arrows"] == [{"from": [-10.7, 9.1], "dest": [6.2, 4.8], "bend": 0.12}]
    assert [l["text"] for l in scenes[2]["labels"]] == ["Mali"]  # unknown place "Atlantis" is dropped, not invented
    assert scenes[-1]["source"] == "Source: Wikipedia"
    publish = spec["publish"]
    assert publish["title"].startswith("The River Niger") and publish["title"].endswith(" #Shorts") and len(publish["title"]) <= 100
    assert "#Shorts" in publish["description"]
    assert "##" not in publish["description"] and "#RiverNiger" in publish["description"]  # model hashtags are cleaned, not doubled
    assert 'Facts from Wikipedia: "Niger River"' in publish["description"]
    assert "River Niger" in publish["tags"] and len(mock.requests) == 1
    assert mock.requests[0]["model"] == "openai/gpt-oss-120b" and mock.requests[0]["reasoning_effort"] == "low"
    assert "niger river" in setup  # topic recorded so it is not repeated
    assert result["scenes"][0]["title"] and result["source_url"].endswith("/Niger_River")


@pytest.mark.anyio
async def test_coordinates_come_from_wikipedia_never_from_the_model(setup):
    draft = good_draft()
    draft["sentences"][0]["lon"], draft["sentences"][0]["lat"] = 120.0, -45.0  # a model trying to supply its own
    groq(draft)
    scene = (await run())["spec"]["scene_plan"]["scenes"][0]
    assert scene["focus"]["lon"] == -10.7 and scene["focus"]["lat"] == 9.1


@pytest.mark.anyio
async def test_invented_quote_is_rejected_then_corrected(setup):
    bad = good_draft()
    bad["sentences"][3]["source_quote"] = "The Niger is the longest river in all of Africa and the world"
    mock = groq(bad, good_draft())
    result = await run()
    assert len(mock.requests) == 2
    feedback = mock.requests[1]["messages"][-1]["content"]
    assert "Sentence 4" in feedback and "word for word" in feedback
    assert result["topic"] == "Niger River"


@pytest.mark.anyio
async def test_digits_in_narration_are_rejected(setup):
    bad = good_draft()
    bad["sentences"][0]["text"] = "The River Niger begins in the highlands of Guinea, only 240 kilometres from the Atlantic Ocean."
    mock = groq(bad, good_draft())
    await run()
    assert "digits" in mock.requests[1]["messages"][-1]["content"]


@pytest.mark.anyio
async def test_gives_up_with_a_clear_message_after_all_repair_rounds(setup):
    bad = good_draft()
    bad["sentences"][1]["source_quote"] = "completely made up"
    mock = groq(bad, bad, bad, bad)
    with pytest.raises(HTTPException) as caught:
        await run()
    assert len(mock.requests) == 4  # first draft plus three repair rounds
    assert caught.value.status_code == 502 and "fact checks" in caught.value.detail
    assert not setup  # a failed topic is not marked used


@pytest.mark.anyio
async def test_fallback_model_is_used_when_the_main_one_is_rate_limited(setup):
    mock = groq(httpx.Response(429, json={"error": "rate limit"}), good_draft())
    await run()
    assert [r["model"] for r in mock.requests] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]


@pytest.mark.anyio
async def test_groq_rate_limit_falls_back_to_gemini_and_succeeds(setup, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    groq_mock = groq(httpx.Response(429, json={"error": "rate limit"}), httpx.Response(429, json={"error": "rate limit"}))
    gemini_mock = gemini(good_draft())
    result = await run()
    assert result["topic"] == "Niger River"
    assert [r["model"] for r in groq_mock.requests] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    assert len(gemini_mock.requests) == 1
    sent = gemini_mock.requests[0]
    assert sent["url"].endswith("/models/gemini-helium:generateContent")
    assert sent["headers"]["x-goog-api-key"] == "gemini-test"
    assert sent["body"]["systemInstruction"]["parts"][0]["text"] == gen.SYSTEM_PROMPT
    expected = gen.build_messages("Niger River", {"title": "Niger River", "text": SOURCE})
    assert sent["body"]["contents"] == [{"role": "user", "parts": [{"text": expected[1]["content"]}]}]
    assert sent["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert sent["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}
    assert result["spec"]["scene_plan"]["scenes"][0]["narration_excerpt"] == good_draft()["sentences"][0]["text"]
    assert "niger river" in setup


@pytest.mark.anyio
async def test_every_provider_failing_returns_a_clear_error_naming_them(setup, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    monkeypatch.setattr(settings, "cerebras_api_key", "csk-test")
    groq(httpx.Response(429, json={"error": "rate limit"}), httpx.Response(429, json={"error": "rate limit"}))
    gemini(httpx.Response(429, json={"error": "quota"}))
    cerebras(httpx.Response(503, json={"error": "busy"}))
    with pytest.raises(HTTPException) as caught:
        await run()
    assert caught.value.status_code == 502
    detail = caught.value.detail
    for name in ("Groq", "Gemini", "Cerebras", "openai/gpt-oss-120b: HTTP 429", "gemini-helium: HTTP 429", "gpt-oss-120b: HTTP 503"):
        assert name in detail
    assert "unavailable" in detail and "Try again in a minute" in detail
    assert not setup


@pytest.mark.anyio
async def test_gemini_failure_falls_back_to_cerebras_when_configured(setup, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    monkeypatch.setattr(settings, "cerebras_api_key", "csk-test")
    groq(httpx.Response(429, json={"error": "rate limit"}), httpx.Response(500, json={"error": "server"}))
    gemini(httpx.Response(429, json={"error": "quota"}))
    cerebras_mock = cerebras(good_draft())
    result = await run()
    assert result["topic"] == "Niger River"
    assert len(cerebras_mock.requests) == 1
    sent = cerebras_mock.requests[0]
    assert sent["model"] == "gpt-oss-120b"
    assert sent["messages"] == gen.build_messages("Niger River", {"title": "Niger River", "text": SOURCE})
    assert sent["response_format"] == {"type": "json_object"}


@pytest.mark.anyio
async def test_missing_key_and_rejected_key_are_explained(setup, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "")
    with pytest.raises(HTTPException) as caught:
        await run()
    assert caught.value.status_code == 424 and "GROQ_API_KEY" in caught.value.detail
    monkeypatch.setattr(settings, "groq_api_key", "gsk-bad")
    groq(httpx.Response(401, json={"error": "invalid"}))
    with pytest.raises(HTTPException) as caught:
        await run()
    assert caught.value.status_code == 424 and "rejected" in caught.value.detail


@pytest.mark.anyio
async def test_scenes_that_cannot_be_placed_are_sent_back(setup, monkeypatch):
    monkeypatch.setattr(gen, "_WIKI_TRANSPORT", httpx.MockTransport(
        wiki_handler(titles_known={"Mali": (-2.0, 17.0)}, point=None)
    ))
    mock = groq(good_draft(), good_draft(), good_draft(), good_draft())
    with pytest.raises(HTTPException):
        await run()
    assert "Too few scenes" in mock.requests[1]["messages"][-1]["content"]


@pytest.mark.anyio
async def test_typed_topic_is_resolved_and_not_recorded(setup):
    groq(good_draft())
    result = await run("river niger")
    assert result["topic"] == "Niger River" and not setup


@pytest.mark.anyio
async def test_topic_rotation_skips_used_topics_and_restarts_when_all_used(setup, monkeypatch):
    monkeypatch.setattr(gen, "TOPICS", ["A", "B", "C"])
    setup.update({"a", "b"})
    assert await gen.next_topics(FakeSession(), 3) == ["C"]
    setup.update({"c"})
    assert sorted(await gen.next_topics(FakeSession(), 3)) == ["A", "B", "C"] and not setup


@pytest.mark.anyio
async def test_unusable_article_is_skipped_for_the_next_topic(setup, monkeypatch):
    monkeypatch.setattr(gen, "TOPICS", ["Missing Page", "Niger River"])
    monkeypatch.setattr(gen.random, "shuffle", lambda items: None)
    groq(good_draft())
    assert (await run())["topic"] == "Niger River"


def test_headline_validation_rejects_textbook_labels_and_long_titles():
    assert gen.headline_problems("Colonial Era")
    assert gen.headline_problems("Lock Expansion")
    assert gen.headline_problems("Population Count")
    assert gen.headline_problems("Modern Measurement")
    assert gen.headline_problems("World Heritage")
    assert gen.headline_problems("Why this border should be simple and normal now")  # 9 words
    assert gen.headline_problems("Defying expectations")  # 2-word label
    assert gen.headline_problems("Four borders share a vanishing lake")  # flat label
    assert not gen.headline_problems("Why this tiny border shouldn't exist")
    assert not gen.headline_problems("What is hidden under this border?")
    # 8-word questions are accepted now.
    assert not gen.headline_problems("Why did this giant lake shrink so fast?")
    assert not gen.headline_problems("How can a single island be so complex?")
    assert not gen.headline_problems("Why is this small island so crowded?")


@pytest.mark.anyio
async def test_textbook_headline_is_rejected_then_regenerated(setup):
    bad = good_draft()
    bad["sentences"][1]["title"] = "Lock Expansion"
    mock = groq(bad, good_draft())
    result = await run()
    assert len(mock.requests) == 2
    feedback = mock.requests[1]["messages"][-1]["content"]
    assert "Lock Expansion" in feedback and "Wikipedia section title" in feedback
    assert result["scenes"][1]["title"] == "It runs away from the ocean"


@pytest.mark.anyio
async def test_long_hook_headline_is_kept_not_cut_at_26_chars(setup):
    draft = good_draft()
    draft["sentences"][0]["title"] = "Why this tiny border shouldn't exist"
    groq(draft)
    title = (await run())["spec"]["scene_plan"]["scenes"][0]["title"]
    assert title == "Why this tiny border shouldn't exist" and len(title) > 26


@pytest.mark.anyio
async def test_date_opening_and_non_looping_close_are_rejected(setup):
    bad = good_draft()
    bad["sentences"][0]["text"] = "In nineteen sixty-seven the two countries drew a line through the mountains."
    bad["sentences"][-1]["text"] = "And that is the end of the story for today."
    mock = groq(bad, good_draft())
    await run()
    feedback = mock.requests[1]["messages"][-1]["content"]
    assert "slow setup" in feedback and "loop back" in feedback


def test_publish_block_keeps_shorts_rules():
    publish = gen._publish_block(good_draft(), "Niger River", "Niger River")
    assert len(publish["title"]) <= 100 and publish["title"].endswith(" #Shorts")
    hashtags = [part for part in publish["description"].split() if part.startswith("#")]
    assert 5 <= len(hashtags) <= 6
    assert 'Facts from Wikipedia: "Niger River" (CC BY-SA 4.0).' in publish["description"]


def test_generate_endpoint_returns_the_review_payload(setup, monkeypatch):
    groq(good_draft())
    app = FastAPI()
    app.include_router(gen.router)

    async def allowed(): return None
    async def session(): yield FakeSession()

    app.dependency_overrides[require_app_token] = allowed
    app.dependency_overrides[get_session] = session
    body = TestClient(app).post("/v1/engine2/generate", json={}).json()
    assert set(body) >= {"topic", "narration", "scenes", "publish", "spec", "source_url", "warnings"}


def test_source_quote_matches_number_words_digits_and_km2():
    source = "the open water area decreasing from 25,000 km\u00b2 in 1960 to just 2,000 km\u00b2 in the 1980s"
    quote = "open water area decreasing from twenty-five thousand km2 in 1960 to just 2000 km2"
    assert gen._norm(quote) in gen._norm(source)
    assert gen._norm("two thousand km\u00b2") in gen._norm("2,000 km2")
    draft = lake_chad_draft()
    problems = gen.check_draft(draft, LAKE_CHAD_SOURCE)
    assert not any("source_quote" in problem for problem in problems)


@pytest.mark.anyio
async def test_three_repair_rounds_are_given_before_giving_up(setup):
    bad = good_draft()
    bad["sentences"][3]["source_quote"] = "The Niger is the longest river in all of Africa and the world"
    mock = groq(bad, bad, bad, good_draft())
    result = await run()
    assert len(mock.requests) == 4
    for request in mock.requests[1:]:
        feedback = request["messages"][-1]["content"]
        assert "Sentence 4: the source_quote was not found word for word in the SOURCE" in feedback
    assert result["topic"] == "Niger River"


@pytest.mark.anyio
async def test_unknown_center_falls_back_to_a_place_in_the_source_quote(setup):
    draft = good_draft()
    draft["sentences"][1]["center"] = "Unknown Region"
    draft["sentences"][1]["source_quote"] = "taking a path first northeast and then southeast before reaching the Gulf of Guinea"
    groq(draft)
    scene = (await run())["spec"]["scene_plan"]["scenes"][1]
    assert scene["focus"] == {"lon": 0.0, "lat": 3.0, "span": 70.0}


@pytest.mark.anyio
async def test_unknown_center_with_no_quote_place_falls_back_to_article_coordinates(setup):
    draft = good_draft()
    draft["sentences"][1]["center"] = "Unknown Region"
    draft["sentences"][1]["source_quote"] = "but the river runs in a 4,180 km arc"
    groq(draft)
    scene = (await run())["spec"]["scene_plan"]["scenes"][1]
    assert scene["focus"] == {"lon": -10.0, "lat": 9.0, "span": 70.0}


@pytest.mark.anyio
async def test_no_topic_tries_at_least_six_candidates(setup, monkeypatch):
    seen = {}

    async def fake_next(session, count=3):
        seen["count"] = count
        return [f"Missing {i}" for i in range(1, 6)] + ["Niger River"]

    monkeypatch.setattr(gen, "next_topics", fake_next)
    groq(good_draft())
    result = await run()
    assert seen["count"] >= 6
    assert result["topic"] == "Niger River"


LAKE_CHAD_SOURCE = (
    "Lake Chad is a historically large, shallow, endorheic lake in Central Africa, which has varied in size over the centuries. "
    "According to the Food and Agriculture Organization, the open water area decreasing from 25,000 km\u00b2 in 1960 to just 2,000 km\u00b2 in the 1980s. "
    "The lake is fed by the Chari River and the Logone River, which bring water from the south. "
    "Four countries share its basin: Chad, Cameroon, Niger and Nigeria. "
    "The Sahel region surrounds the lake, and N'Djamena, the capital of Chad, lies near its shore. "
    "The lake is very shallow, with an average depth of only about 1.5 metres. "
    "Today the lake is a small remnant of its former size, and the shrinkage has caused tension among the countries that share it. "
    "Fishermen and farmers depend on the lake, and its islands have been settled for centuries. "
    "Some scientists say climate change and heavy water use have made the lake shrink further."
)

LAKE_CHAD_PLACES = {
    "Lake Chad": (14.0, 13.0), "Chad": (15.0, 15.0), "Cameroon": (12.0, 6.0),
    "Niger": (8.0, 17.0), "Nigeria": (8.0, 9.6), "Sahel": (10.0, 15.0),
    "N'Djamena": (15.0, 12.0), "Chari River": (16.0, 10.0), "Logone River": (15.5, 9.0),
}


def lake_chad_draft():
    return {
        "sentences": [
            sentence("This border shouldn't exist, yet four countries still share one vanishing lake.",
                     "Four countries share its basin: Chad, Cameroon, Niger and Nigeria", "Lake Chad", country="Chad",
                     title="Why do four countries share this vanishing lake"),
            sentence("The open water area shrank from twenty-five thousand square kilometres in nineteen sixty to just two thousand.",
                     "open water area decreasing from twenty-five thousand km2 in 1960 to just 2000 km2", "Lake Chad",
                     country="Chad", title="Why did this giant lake shrink so fast?"),
            sentence("The Chari River and the Logone River bring water from the south into the shallow basin.",
                     "The lake is fed by the Chari River and the Logone River", "Chari River", country="Chad",
                     title="What is hidden beneath the shallow water?"),
            sentence("Four countries share its basin, and the Sahel region surrounds the lake on every side.",
                     "Four countries share its basin: Chad, Cameroon, Niger and Nigeria", "Sahel",
                     title="Who still depends on this shrinking lake?"),
            sentence("The capital of Chad, N'Djamena, lies near the shore of this shallow lake.",
                     "N'Djamena, the capital of Chad, lies near its shore", "N'Djamena", country="Chad",
                     title="Why is a capital built beside this lake?"),
            sentence("So four countries still share a vanishing lake, and its shrinkage causes tension.",
                     "the shrinkage has caused tension among the countries that share it", "Lake Chad", scale="wide",
                     title="Why does this vanishing lake still cause tension?"),
        ],
        "youtube": {"title": "Lake Chad: Four Countries, One Vanishing Lake",
                    "description": "Four countries share a lake that keeps shrinking. Here is why the water is disappearing.",
                    "hashtags": ["LakeChad", "Africa", "#maps"], "tags": ["Lake Chad", "Africa"]},
    }


@pytest.mark.anyio
async def test_lake_chad_case_passes_end_to_end(setup, monkeypatch):
    monkeypatch.setattr(gen, "_WIKI_TRANSPORT", httpx.MockTransport(
        topic_wiki_handler("Lake Chad", LAKE_CHAD_SOURCE, LAKE_CHAD_PLACES, point=(14.0, 13.0))
    ))
    bad = lake_chad_draft()
    bad["sentences"][0]["title"] = "Four borders share a vanishing lake"
    mock = groq(bad, lake_chad_draft())
    result = await run("Lake Chad")
    feedback = mock.requests[1]["messages"][-1]["content"]
    assert "is a flat label" in feedback
    assert result["topic"] == "Lake Chad"
    validate_spec(result["spec"])
    titles = [scene["title"] for scene in result["scenes"]]
    assert titles[0] == "Why do four countries share this vanishing lake"
    assert titles[1] == "Why did this giant lake shrink so fast?"


SAHEL_SOURCE = (
    "The Sahel is the ecoclimatic and biogeographic realm of transition in Africa between the Sahara to the north and the Sudanian savanna to the south. "
    "Having a hot semi-arid climate, it stretches across the south-central latitudes of Northern Africa between the Atlantic Ocean and the Red Sea. "
    "The name is derived from the Arabic word for coast or shore. "
    "The Sahel covers parts of Senegal, Mauritania, Mali, Burkina Faso, Niger, Nigeria, Chad and Sudan. "
    "The region is mostly flat and dry, with a short rainy season and long droughts. "
    "Lake Chad lies in the Sahel and has shrunk sharply since the nineteen sixties. "
    "The Niger River bends through the western Sahel near Timbuktu, and farmers there grow millet and sorghum. "
    "The people of the Sahel have adapted to the dry climate with grazing herds and trade routes across the desert. "
    "Some scientists warn that the Sahara is moving south into the Sahel and making the land drier."
)

SAHEL_PLACES = {
    "Sahel": (10.0, 15.0), "Sahara": (10.0, 23.0), "Lake Chad": (14.0, 13.0),
    "Niger River": (-3.0, 14.0), "Timbuktu": (-3.0, 16.8), "Mali": (-2.0, 17.0),
    "Niger": (8.0, 17.0), "Chad": (15.0, 15.0),
}


def sahel_draft():
    return {
        "sentences": [
            sentence("This dry strip of Africa shouldn't exist, yet it stretches from the Atlantic to the Red Sea.",
                     "stretches across the south-central latitudes of Northern Africa between the Atlantic Ocean and the Red Sea",
                     "Sahel", scale="wide", title="Why does this dry strip stretch across Africa"),
            sentence("The name Sahel comes from the Arabic word for coast or shore.",
                     "The name is derived from the Arabic word for coast or shore", "Sahel",
                     title="What does the name Sahel really mean?"),
            sentence("Lake Chad lies inside this dry region and has shrunk sharply since the sixties.",
                     "Lake Chad lies in the Sahel and has shrunk sharply since the nineteen sixties", "Sahelian Steppe",
                     title="Why did this giant lake shrink so fast?"),
            sentence("The Niger River bends through the western Sahel near the old city of Timbuktu.",
                     "The Niger River bends through the western Sahel near Timbuktu", "Niger River", country="Mali",
                     title="Which river bends through this dry land?"),
            sentence("Farmers there grow millet and sorghum, and herders move their animals across the desert.",
                     "farmers there grow millet and sorghum", "Timbuktu", country="Mali",
                     title="How do people farm such dry ground?"),
            sentence("So this dry strip of Africa still stretches from the ocean to the Red Sea.",
                     "it stretches across the south-central latitudes of Northern Africa between the Atlantic Ocean and the Red Sea",
                     "Sahel", scale="wide", title="How does this dry strip still shape Africa?"),
        ],
        "youtube": {"title": "The Sahel: Why This Dry Strip Is So Important",
                    "description": "A dry strip of Africa sits between the Sahara and the savanna. Here is how people live there.",
                    "hashtags": ["Sahel", "Africa", "#maps"], "tags": ["Sahel", "Africa"]},
    }


@pytest.mark.anyio
async def test_sahel_case_recovers_with_quote_place_fallback(setup, monkeypatch):
    monkeypatch.setattr(gen, "_WIKI_TRANSPORT", httpx.MockTransport(
        topic_wiki_handler("Sahel", SAHEL_SOURCE, SAHEL_PLACES, point=None)
    ))
    bad = copy.deepcopy(sahel_draft())
    flat_quote = "The region is mostly flat and dry, with a short rainy season and long droughts"
    for index, item in enumerate(bad["sentences"], start=1):
        item["center"] = f"Unknown Place {index}"
        item["labels"], item["arrow_from"], item["arrow_to"] = [], None, None
        if index == 2:
            item["source_quote"] = "The name is derived from the Arabic word for coast or shore"
        elif index == 5:
            item["source_quote"] = "farmers there grow millet and sorghum"
        else:
            item["source_quote"] = flat_quote
    mock = groq(bad, sahel_draft())
    result = await run("Sahel")
    feedback = mock.requests[1]["messages"][-1]["content"]
    assert "Too few scenes could be placed on the map" in feedback
    assert result["topic"] == "Sahel"
    validate_spec(result["spec"])
    scenes = result["spec"]["scene_plan"]["scenes"]
    # Scene 3 names an unknown center, so it falls back to Lake Chad from its own quote.
    assert scenes[2]["focus"] == {"lon": 14.0, "lat": 13.0, "span": 32.0}
    assert all("focus" in scene for scene in scenes)


SRI_LANKA_SOURCE = (
    "Sri Lanka, historically known as Ceylon, is an island country in South Asia. "
    "It lies in the Indian Ocean, southwest of the Bay of Bengal, and is separated from the Indian peninsula by the Gulf of Mannar and the Palk Strait. "
    "Sri Lanka has a population of about twenty-two million people and is one of the most densely populated countries in Asia. "
    "The island is home to many religions, languages and ethnic groups, including Sinhalese, Tamils and Muslims. "
    "The capital is Sri Jayawardenepura Kotte, and the largest city is Colombo. "
    "The central highlands are cooler and wetter than the coastal plains, and they grow tea. "
    "Kandy is a major city in the central hills, and the ancient rock fortress of Sigiriya draws many visitors. "
    "The island has a long history of trade, colonial rule by Portugal, the Netherlands and Britain, and independence in nineteen forty-eight."
)

SRI_LANKA_PLACES = {
    "Sri Lanka": (80.7, 7.8), "Indian Ocean": (80.0, 5.0), "India": (78.0, 22.0),
    "Palk Strait": (79.8, 9.3), "Colombo": (79.86, 6.93), "Kandy": (80.63, 7.29),
    "Sigiriya": (80.75, 7.95), "Bay of Bengal": (88.0, 15.0),
}


def sri_lanka_draft():
    return {
        "sentences": [
            sentence("This small island shouldn't hold so many different peoples, yet it does.",
                     "The island is home to many religions, languages and ethnic groups, including Sinhalese, Tamils and Muslims",
                     "Sri Lanka", country="Sri Lanka", scale="close", title="Why is this small island so crowded?"),
            sentence("It holds about twenty-two million people, which makes it one of the most crowded countries in Asia.",
                     "Sri Lanka has a population of about twenty-two million people and is one of the most densely populated countries in Asia",
                     "Sri Lanka", country="Sri Lanka", title="How can a single island be so complex?"),
            sentence("The Palk Strait separates the island from the Indian peninsula to the north.",
                     "separated from the Indian peninsula by the Gulf of Mannar and the Palk Strait", "Palk Strait",
                     country="Sri Lanka", title="What separates this island from India?"),
            sentence("The largest city is Colombo, while the capital is Sri Jayawardenepura Kotte.",
                     "The capital is Sri Jayawardenepura Kotte, and the largest city is Colombo", "Colombo",
                     country="Sri Lanka", title="Why is the biggest city not the capital?"),
            sentence("In the central hills, Kandy sits in cooler country where tea grows on the green slopes.",
                     "The central highlands are cooler and wetter than the coastal plains, and they grow tea", "Kandy",
                     country="Sri Lanka", title="Where does tea grow in the cool hills?"),
            sentence("So this small island still holds many peoples and deep differences across its hills.",
                     "The island is home to many religions, languages and ethnic groups, including Sinhalese, Tamils and Muslims",
                     "Kandy", country="Sri Lanka", scale="wide", title="Why does this small island still surprise us?"),
        ],
        "youtube": {"title": "Sri Lanka: Why This Small Island Is So Complex",
                    "description": "A small island holds many peoples, languages and religions. Here is how that happened.",
                    "hashtags": ["SriLanka", "Asia", "#maps"], "tags": ["Sri Lanka", "Asia"]},
    }


@pytest.mark.anyio
async def test_sri_lanka_case_passes_end_to_end(setup, monkeypatch):
    monkeypatch.setattr(gen, "_WIKI_TRANSPORT", httpx.MockTransport(
        topic_wiki_handler("Sri Lanka", SRI_LANKA_SOURCE, SRI_LANKA_PLACES, point=(80.7, 7.8))
    ))
    bad = sri_lanka_draft()
    bad["sentences"][5]["title"] = "Defying expectations"
    mock = groq(bad, sri_lanka_draft())
    result = await run("Sri Lanka")
    feedback = mock.requests[1]["messages"][-1]["content"]
    assert "Defying expectations" in feedback
    assert "short topic label" in feedback and "flat label" in feedback
    assert result["topic"] == "Sri Lanka"
    validate_spec(result["spec"])
    titles = [scene["title"] for scene in result["scenes"]]
    assert titles[1] == "How can a single island be so complex?"  # 8-word question accepted
    assert titles[5] == "Why does this small island still surprise us?"
