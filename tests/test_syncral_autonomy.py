from app.adapters.discovery import DISCOVERY_TERMS
from app.main import app, normalize_schedule_slots
from app.models import SyncralControl


def test_syncral_control_defaults_to_inactive_with_no_publishing_schedule():
    columns = SyncralControl.__table__.columns
    assert columns["activated"].default.arg is False
    assert columns["paused"].default.arg is False
    assert columns["daily_limit"].default.arg == 0
    assert columns["schedule_slots"].default.arg(None) == []
    assert columns["timezone_name"].default.arg == "Africa/Lagos"


def test_autonomy_endpoints_are_registered():
    paths = set(app.openapi()["paths"])
    assert "/v1/autonomy/status" in paths
    assert "/v1/autonomy/activate" in paths
    assert "/v1/autonomy/pause" in paths
    assert "/v1/autonomy/schedule" in paths
    assert "/v1/worker/autonomy/tick" in paths


def test_discovery_terms_cover_multiple_entertainment_categories():
    terms = {term.lower() for term in DISCOVERY_TERMS}
    assert "podcast highlights" in terms
    assert "comedy creator" in terms
    assert "music commentary creator" in terms
    assert "sports entertainment commentary" in terms
    assert "variety gaming streamer" in terms
    assert "science explainer creator" in terms
    assert "personal finance creator" in terms
    assert "beauty creator" in terms

def test_schedule_accepts_user_defined_count_and_sorts_times():
    assert normalize_schedule_slots(["21:15", "07:30", "12:00"]) == ["07:30", "12:00", "21:15"]
    assert normalize_schedule_slots([]) == []


def test_schedule_rejects_invalid_or_duplicate_times():
    for values in (["25:00"], ["10:60"], ["09:00", "09:00"], ["9:00"]):
        try:
            normalize_schedule_slots(values)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected invalid schedule to fail: {values}")
