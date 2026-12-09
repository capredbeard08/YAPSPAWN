from app.adapters.discovery import DISCOVERY_TERMS
from app.main import app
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
