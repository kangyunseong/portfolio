"""Live-analysis contract tests. All provider IO is mocked; no external calls."""

from copy import deepcopy
import json
import time
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from shapely import box
from shapely.geometry import mapping
from app.activity import calculator as engine, live_analysis as ai


class Deferred:
    def __init__(self):
        self.calls = []

    def submit(self, fn, *args):
        self.calls.append((fn, args))

    def run(self):
        fn, args = self.calls.pop(0)
        fn(*args)


@pytest.fixture
def runtime(monkeypatch):
    ai._jobs.clear()
    ai._requests.clear()
    ai._attempts.clear()
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret-not-for-response")
    monkeypatch.setattr(
        ai, "build_opener", lambda *a: pytest.fail("unexpected external call")
    )
    queue = Deferred()
    monkeypatch.setattr(ai, "_pool", queue)
    case = {
        "id": "gunpo26a",
        "label": "이번 AI 공간",
        "floor": mapping(box(0, 0, 500, 600)),
        "walls": mapping(box(0, 0, 0, 0)),
        "free": mapping(box(0, 0, 500, 600).difference(box(0, 400, 40, 500))),
        "entry": [250, 0, 90],
        "fixtures": [
            {
                "id": "kitchen",
                "label": "주방",
                "bounds": [0, 400, 40, 500],
                "side": "right",
            }
        ],
        "width_cm": 500,
        "height_cm": 600,
        "cm_per_px": 1,
        "opening_regions": [],
    }
    calls = []
    monkeypatch.setattr(
        ai,
        "request_body",
        lambda raw, model: {
            "contents": [{"parts": [{"text": "original PNG length " + str(len(raw))}]}]
        },
    )
    monkeypatch.setattr(
        ai, "_provider", lambda body, key, model: calls.append(body) or ai.Semantics()
    )
    sources = []

    def extract(raw, semantic, **options):
        sources.append(options["source"])
        return {
            "candidate_case": deepcopy(case),
            "issues": [],
            "signature": "fresh-extraction",
        }

    monkeypatch.setattr(ai, "extract", extract)
    monkeypatch.setattr(ai, "propose_layout", lambda value, **kwargs: [])
    return queue, case, calls, sources
