"""Companion API: PIN, due cards, review submission and the mobile page."""
from __future__ import annotations

import pathlib
import socket

import pytest

import server.api as api_module
from core.scheduler import SM2Scheduler
from server.api import CompanionAPI, CompanionError
from server.app import CompanionServer, MOBILE_HTML, create_app

pytest.importorskip("fastapi", reason="install the companion extra to test the HTTP surface")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def api(tmp_path, store, deck_catalog, clock, monkeypatch):
    media = tmp_path / "media"
    media.mkdir()
    monkeypatch.setattr(api_module, "media_dir", lambda: media)
    store.add_cards(
        [
            {"id": "imp-media-1", "front": "Coffee, please", "back": "Un café, por favor", "tags": ["media"], "audio": str(media / "line.wav")},
        ],
        "imported",
        "Spanish (Latin America)",
        "Imported",
        "test",
    )
    (media / "line.wav").write_bytes(b"RIFF" + b"\x00" * 2000)
    return CompanionAPI(store, deck_catalog, SM2Scheduler(), "482100", clock)


def test_pin_is_required_and_checked(api):
    assert api.check_token("482100")
    assert api.check_token("Bearer 482100")
    assert not api.check_token("1234")
    assert not api.check_token(None)
    assert not api.check_token("Bearer ")
    with pytest.raises(CompanionError):
        CompanionAPI(api.store, api.catalog, api.scheduler, "")
    with pytest.raises(CompanionError):
        CompanionAPI(api.store, api.catalog, api.scheduler, "12345")


def test_due_cards_are_sorted_and_limited(api):
    rows = api.due(limit=5)
    assert len(rows) == 5
    assert all(row["id"] and row["front"] for row in rows)
    assert [row["due"] for row in rows] == sorted(row["due"] for row in rows)
    assert all(row["due"] <= api.clock() for row in rows)
    assert api.due(limit=1)[0]["id"] == rows[0]["id"]


def test_review_writes_a_companion_event(api):
    card = api.due(limit=1)[0]
    result = api.review(card["id"], 3)
    assert result["rating"] == 3 and result["due"] > api.clock()
    events = [event for event in api.store.review_events() if event["card_id"] == card["id"]]
    assert events[0]["source"] == "companion"
    assert api.due(limit=60)[0]["id"] != card["id"], "the reviewed card is no longer due"


def test_review_rejects_bad_ratings_and_cards(api):
    card = api.due(limit=1)[0]
    for rating in (0, 5, "x", None):
        with pytest.raises(CompanionError):
            api.review(card["id"], rating)
    with pytest.raises(CompanionError):
        api.review("no-such-card", 3)


def test_audio_is_served_only_from_the_media_folder(api, tmp_path):
    found = api.audio_for("imp-media-1")
    assert found is not None and found.name == "line.wav"
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"x")
    api.store.add_cards(
        [{"id": "bad-audio", "front": "a", "back": "b", "tags": [], "audio": str(outside)}],
        "imported", "Spanish (Latin America)", "Imported", "test",
    )
    assert api.audio_for("bad-audio") is None
    assert api.audio_for("missing") is None


def test_http_surface_requires_the_pin_and_reviews(api):
    client = TestClient(create_app(api))
    assert client.get("/api/due").status_code == 401
    assert client.get("/api/due", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/").status_code == 200
    assert "Again" in MOBILE_HTML and "Show answer" in MOBILE_HTML
    assert "https://" not in MOBILE_HTML.split("<script>")[0]

    headers = {"Authorization": "Bearer 482100"}
    status = client.get("/api/status", headers=headers)
    assert status.status_code == 200 and status.json()["cards"] >= 10
    due = client.get("/api/due?limit=2", headers=headers).json()
    assert len(due) == 2
    reviewed = client.post("/api/review", headers=headers, json={"card_id": due[0]["id"], "rating": 4})
    assert reviewed.status_code == 200 and reviewed.json()["rating"] == 4
    bad = client.post("/api/review", headers=headers, json={"card_id": due[0]["id"], "rating": 9})
    assert bad.status_code == 400
    assert client.get("/api/audio/imp-media-1", headers=headers).status_code == 200
    assert client.get("/api/audio/unknown", headers=headers).status_code == 404
    assert client.get("/api/audio/imp-media-1?token=482100").status_code == 200


def test_query_token_is_accepted_only_for_audio(api):
    client = TestClient(create_app(api))
    assert client.get("/api/status?token=482100").status_code == 401
    assert client.get("/api/due?token=482100").status_code == 401
    assert client.get("/api/audio/imp-media-1?token=482100").status_code == 200


def test_repeated_wrong_pins_are_throttled(api):
    client = TestClient(create_app(api))
    wrong = {"Authorization": "Bearer wrong"}
    for _ in range(5):
        assert client.get("/api/status", headers=wrong).status_code == 401
    assert client.get("/api/status", headers=wrong).status_code == 429


def test_due_queue_uses_the_desktop_language(api):
    spanish = CompanionAPI(
        api.store,
        api.catalog,
        api.scheduler,
        "482100",
        api.clock,
        language="Spanish (Latin America)",
    )
    rows = spanish.due(limit=60)
    assert rows
    assert all(row["language"] == "Spanish (Latin America)" for row in rows)


def test_bind_failure_is_reported(api):
    hold = socket.socket()
    hold.bind(("127.0.0.1", 0))
    hold.listen()
    port = hold.getsockname()[1]
    server = CompanionServer(api, port=port)
    try:
        with pytest.raises(RuntimeError):
            server.start()
        assert not server.running
    finally:
        server.stop()
        hold.close()
