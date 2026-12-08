"""Added December 2026 for this showcase, not historical project achievements."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.main import app
from app.core.database import get_session
from app.activity import live_analysis
from support.basic import engine, register, create_housing, pytestmark


@pytest.fixture
def separate_sessions(engine):
    def dependency():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_session] = dependency
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_conflict_rolls_back_real_request_session_without_manual_rollback(
    separate_sessions,
):
    client = separate_sessions
    _, headers = register(client, "rollback@example.com")
    hid = create_housing(client, headers, is_published=True).json()["id"]
    path = "/api/housing/" + hid
    saved = client.put(
        path + "/registration",
        headers=headers,
        json={"expected_revision": 0, "housing": {"title": "preserved"}, "data": {}},
    )
    assert saved.status_code == 200, saved.text
    rejected = client.put(
        path + "/registration",
        headers=headers,
        json={
            "expected_revision": 0,
            "housing": {"title": "must not persist"},
            "data": {},
        },
    )
    assert rejected.status_code == 409
    actual = client.get(path + "/bundle").json()
    assert actual["housing"]["title"] == "preserved"
    assert actual["content"]["revision"] == 1


def test_two_concurrent_updates_have_one_winner(separate_sessions):
    client = separate_sessions
    _, headers = register(client, "concurrent@example.com")
    hid = create_housing(client, headers, is_published=True).json()["id"]
    barrier = Barrier(2)

    def update(title):
        barrier.wait(timeout=10)
        response = client.put(
            "/api/housing/" + hid + "/registration",
            headers=headers,
            json={"expected_revision": 0, "housing": {"title": title}, "data": {}},
        )
        return title, response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(update, ["first writer", "second writer"]))
    assert sorted(code for _, code in results) == [200, 409], results
    winner = next(title for title, code in results if code == 200)
    current = client.get("/api/housing/" + hid + "/bundle").json()
    assert current["housing"]["title"] == winner
    assert current["content"]["revision"] == 1


def test_paid_provider_is_blocked_before_network(monkeypatch):
    monkeypatch.setattr(
        live_analysis, "build_opener", lambda *args: pytest.fail("Network must not run")
    )
    with pytest.raises(live_analysis.ProviderFailure) as result:
        live_analysis._provider({}, "synthetic-test-value", "unused")
    assert result.value.code == "disabled_in_showcase"


def test_synthetic_fixture_uses_no_real_media():
    from demo_data import synthetic_case, synthetic_png

    case = synthetic_case()
    assert case["data_kind"] == "synthetic"
    assert case["width_cm"] == 500 and case["height_cm"] == 600
    assert synthetic_png().startswith(b"\x89PNG\r\n\x1a\n")


def test_legacy_paid_routes_are_not_exposed():
    with TestClient(app) as client:
        paths = client.get("/openapi.json").json()["paths"]
        assert "/activity-api/analyses" not in paths
        assert "/api/housing/{housing_id}/floorplan-analysis" in paths
