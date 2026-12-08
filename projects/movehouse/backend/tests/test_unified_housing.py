"""PostgreSQL cross-client persistence, ownership, atomic edits and saved-AI computation."""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID, uuid4
import cv2
import numpy as np
import pytest
from sqlalchemy.orm import Session
from support.basic import (
    engine,
    session,
    client,
    account,
    create_housing,
    register,
    pytestmark,
)
from support.live import runtime
from app.domains.content import activity
from app.domains.content.activity_models import HousingActivityAnalysis
from app.domains.content.models import HousingContent
from app.domains.housing.models import Housing
from app.domains.users.models import User


def upload(client, headers, hid, kind="floorplan", value=240):
    _, encoded = cv2.imencode(".png", np.full((40, 40, 3), value, dtype=np.uint8))
    r = client.post(
        "/api/housing/" + hid + "/attachments",
        params={"kind": kind, "filename": "도면.png"},
        headers=headers | {"Content-Type": "image/png"},
        content=encoded.tobytes(),
    )
    assert r.status_code == 201, r.text
    return r.json(), encoded.tobytes()


def test_cross_client_bundle_files_private_access_and_atomic_conflict(
    client, account, monkeypatch, tmp_path
):
    monkeypatch.setenv("MOVEHOUSE_UPLOAD_DIR", str(tmp_path))
    _, headers = account
    h = create_housing(client, headers).json()
    hid = h["id"]
    image, raw = upload(client, headers, hid)
    photo, _ = upload(client, headers, hid, "photo")
    data = {
        "detail_address": "비공개 301호",
        "photo_ids": [photo["id"]],
        "floorplan_file_id": image["id"],
        "registration": {
            "corridor_width": {"kind": "unknown", "reference": "unsure"},
            "entrance_door_width_cm": "91",
            "threshold_presence": None,
        },
        "additional_information": "등록자가 확인한 내용",
    }
    path = "/api/housing/" + hid
    assert client.get(path + "/bundle").status_code == 404
    saved = client.put(
        path + "/registration",
        headers=headers,
        json={
            "expected_revision": 0,
            "housing": {"title": "서버 통합 저장", "is_published": True},
            "data": data,
        },
    )
    assert saved.status_code == 200, saved.text
    public = client.get(path + "/bundle").json()
    assert public["housing"]["title"] == "서버 통합 저장"
    assert public["content"]["data"]["detail_address"] is None
    assert public["content"]["data"]["registration"]["entrance_door_width_cm"] == "91"
    assert public["content"]["data"]["registration"]["threshold_presence"] is None
    assert client.get(path + "/attachments/" + image["id"]).content == raw
    # Stale update must not modify the basic record or erase any content.
    rejected = client.put(
        path + "/registration",
        headers=headers,
        json={
            "expected_revision": 0,
            "housing": {"title": "덮어쓰기 금지"},
            "data": {},
        },
    )
    assert rejected.status_code == 409
    # Test fixture reuses a Session; explicitly roll back the failed request as production close does.
    from app.core.database import get_session
    from app.main import app

    gen = app.dependency_overrides[get_session]()
    db = next(gen)
    db.rollback()
    assert client.get(path + "/bundle").json()["housing"]["title"] == "서버 통합 저장"
    _, other = register(client, "other-server@example.com")
    assert (
        client.put(
            path + "/registration",
            headers=other,
            json={
                "expected_revision": 1,
                "housing": {"title": "타인 수정"},
                "data": {},
            },
        ).status_code
        == 403
    )
    assert (
        client.get(path + "/bundle", headers=headers).json()["content"]["data"][
            "detail_address"
        ]
        == "비공개 301호"
    )


def test_ai_saved_geometry_survives_memory_loss_and_edits_never_call_ai(
    client, session, account, runtime, monkeypatch, tmp_path
):
    monkeypatch.setenv("MOVEHOUSE_UPLOAD_DIR", str(tmp_path))
    _, headers = account
    queue, case, calls, _ = runtime
    h = create_housing(client, headers, is_published=True).json()
    hid = h["id"]
    image, _ = upload(client, headers, hid)
    saved = client.put(
        "/api/housing/" + hid + "/content",
        headers=headers,
        json={"expected_revision": 0, "data": {"floorplan_file_id": image["id"]}},
    )
    assert saved.status_code == 200

    def persist(housing_id, aid, job):
        record = session.get(HousingActivityAnalysis, aid)
        record.data = {**activity.live._view(job), "case": deepcopy(job.get("case"))}
        session.commit()

    monkeypatch.setattr(activity, "persist_result", persist)
    path = "/api/housing/" + hid + "/floorplan-analysis"
    request = {"request_id": str(uuid4())}
    started = client.post(path, headers=headers, json=request)
    assert started.status_code == 202, started.text
    assert client.post(path, headers=headers, json=request).json() == started.json()
    assert len(queue.calls) == 1
    queue.run()
    ready = client.get(path)
    assert ready.status_code == 200, ready.text
    job = ready.json()
    assert job["status"] == "ready", job
    activity.live._jobs.clear()
    activity.live._requests.clear()
    assert client.get(path).json() == job
    body = {
        "plan_id": hid,
        "analysis_id": job["analysis_id"],
        "targets": ["kitchen"],
        "furniture": [],
    }
    for rotation in (0, 90, 180, 270):
        body["furniture"] = [
            {
                "id": "desk",
                "label": "책상",
                "x": 350,
                "y": 250,
                "width": 60,
                "depth": 40,
                "rotation": rotation,
            }
        ]
        response = client.post("/api/housing/" + hid + "/activity/evaluate", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["analysis_id"] == job["analysis_id"]
        assert response.json()["plan_id"] == hid
    assert len(calls) == 1
    replacement, _ = upload(client, headers, hid, value=180)
    assert (
        client.put(
            "/api/housing/" + hid + "/content",
            headers=headers,
            json={
                "expected_revision": 1,
                "data": {"floorplan_file_id": replacement["id"]},
            },
        ).status_code
        == 200
    )
    assert client.get(path).status_code == 409
    assert client.get("/api/housing/" + hid + "/bundle").json()["analysis"] is None
    assert (
        client.post("/api/housing/" + hid + "/activity/evaluate", json=body).status_code
        == 409
    )
    assert session.get(HousingActivityAnalysis, UUID(job["analysis_id"])) is not None


def test_worker_commits_result_using_independent_database_session(engine, monkeypatch):
    monkeypatch.setattr(activity, "get_engine", lambda: engine)
    owner, hid, aid = uuid4(), uuid4(), uuid4()
    with Session(engine) as db:
        db.add(
            User(
                id=owner,
                email=str(owner) + "@test.example",
                name="테스트",
                password_hash="unused",
                consented_at=datetime.now(timezone.utc),
            )
        )
        db.flush()
        db.add(
            Housing(
                id=hid,
                owner_id=owner,
                title="독립 세션",
                address="서울",
                region="서울",
                housing_type="원룸",
                source_type="demo_sample",
                source_name="테스트",
            )
        )
        db.flush()
        db.add(
            HousingActivityAnalysis(
                id=aid,
                housing_id=hid,
                request_id=uuid4(),
                source_file_id=uuid4(),
                source_sha256="a" * 64,
                data={"status": "running"},
            )
        )
        db.commit()
    activity.persist_result(
        hid,
        aid,
        {
            "status": "failed",
            "message": "테스트 실패 저장",
            "error_code": "provider_timeout",
        },
    )
    with Session(engine) as db:
        assert db.get(HousingActivityAnalysis, aid).data["status"] == "failed"
        db.delete(db.get(Housing, hid))
        db.delete(db.get(User, owner))
        db.commit()


def test_recommendations_use_public_server_catalog_and_unknowns_remain_unknown(
    client, account, monkeypatch
):
    from app.activity import broker_store

    monkeypatch.setattr(
        broker_store, "listings", lambda: pytest.fail("legacy SQLite must not be read")
    )
    _, headers = account
    public = create_housing(client, headers, is_published=True).json()
    private = create_housing(client, headers, title="비공개").json()
    response = client.post("/api/recommendations/housing", json={})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["items"] == []
    assert [r["listing"]["id"] for r in data["others"]] == [public["id"]]
    assert all(r["listing"]["id"] != private["id"] for r in data["others"])
