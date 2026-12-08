"""New synthetic fixture, not an original user listing or an actual AI output."""

import hashlib
import json
from datetime import datetime, timezone
from uuid import UUID

import cv2
import numpy as np
from shapely.geometry import Polygon, box, mapping
from sqlalchemy.orm import Session

from app.core.database import database_url, get_engine
from app.domains.auth.service import PASSWORD_HASH
from app.domains.content.activity_models import HousingActivityAnalysis
from app.domains.content.files import file_path, storage_root
from app.domains.content.models import HousingAttachment, HousingContent
from app.domains.housing.models import Housing
from app.domains.users.models import User

OWNER = UUID("00000000-0000-4000-8000-000000000001")
HOUSING = UUID("00000000-0000-4000-8000-000000000002")
FILE = UUID("00000000-0000-4000-8000-000000000003")
ANALYSIS = UUID("00000000-0000-4000-8000-000000000004")
REQUEST = UUID("00000000-0000-4000-8000-000000000005")
DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = (
    "demo-only-password-123"  # Public synthetic account; never a real credential.
)


def synthetic_case():
    floor = box(0, 0, 500, 600)
    kitchen = box(0, 400, 40, 500)
    return {
        "id": str(HOUSING),
        "label": "합성 원룸 A · 실매물 아님",
        "floor": mapping(floor),
        "walls": mapping(Polygon()),
        "free": mapping(floor.difference(kitchen)),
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
        "entry_opening_width_cm": 120,
        "analysis_id": ANALYSIS.hex,
        "dataset_version": "synthetic-showcase-v1",
        "data_kind": "synthetic",
        "estimated": True,
        "initial_furniture": [
            {
                "id": "desk",
                "label": "책상",
                "x": 350,
                "y": 250,
                "width": 60,
                "depth": 40,
                "rotation": 0,
            }
        ],
    }


def synthetic_png():
    image = np.full((600, 500, 3), 255, dtype=np.uint8)
    cv2.rectangle(image, (2, 2), (497, 597), (20, 20, 20), 3)
    cv2.rectangle(image, (0, 400), (40, 500), (160, 160, 160), -1)
    cv2.putText(
        image,
        "SYNTHETIC / 500 x 600 cm",
        (35, 50),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (0, 0, 0),
        1,
    )
    cv2.putText(
        image, "KITCHEN", (60, 455), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1
    )
    cv2.putText(image, "ENTRY", (220, 85), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
    ok, png = cv2.imencode(".png", image)
    assert ok
    return png.tobytes()


def seed():
    if database_url().database != "movehouse_portfolio_demo":
        raise RuntimeError(
            "Seed is restricted to the dedicated movehouse_portfolio_demo database."
        )
    raw = synthetic_png()
    digest = hashlib.sha256(raw).hexdigest()
    case = synthetic_case()
    case["spatial_hash"] = hashlib.sha256(
        json.dumps(case, sort_keys=True).encode()
    ).hexdigest()
    with Session(get_engine()) as db:
        if db.get(Housing, HOUSING):
            print("Synthetic fixture already exists; existing edits were preserved.")
            return
        db.add(
            User(
                id=OWNER,
                email=DEMO_EMAIL,
                name="합성 시연 계정",
                password_hash=PASSWORD_HASH.hash(DEMO_PASSWORD),
                consented_at=datetime.now(timezone.utc),
            )
        )
        db.flush()
        db.add(
            Housing(
                id=HOUSING,
                owner_id=OWNER,
                title="합성 원룸 A",
                address="가상 지역 예제 주소",
                region="가상 지역",
                housing_type="studio",
                source_type="demo_sample",
                source_name="직접 생성한 합성 자료",
                is_published=True,
            )
        )
        db.flush()
        storage_root().mkdir(parents=True, exist_ok=True)
        file_path(FILE).write_bytes(raw)
        db.add(
            HousingAttachment(
                id=FILE,
                housing_id=HOUSING,
                kind="floorplan",
                filename="synthetic-floorplan.png",
                content_type="image/png",
                size_bytes=len(raw),
                sha256=digest,
            )
        )
        db.add(
            HousingContent(
                housing_id=HOUSING,
                revision=1,
                data={
                    "photo_ids": [],
                    "floorplan_file_id": str(FILE),
                    "detail_address": "합성 상세주소",
                    "additional_information": "실측·실매물·AI 인식 결과가 아닌 재현용 합성 자료이다.",
                },
            )
        )
        db.add(
            HousingActivityAnalysis(
                id=ANALYSIS,
                housing_id=HOUSING,
                request_id=REQUEST,
                source_file_id=FILE,
                source_sha256=digest,
                data={
                    "analysis_id": ANALYSIS.hex,
                    "plan_id": str(HOUSING),
                    "status": "ready",
                    "model": "synthetic-fixture-not-ai",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "expires_at": None,
                    "provider_calls": 0,
                    "image_sha256": digest,
                    "spatial_hash": case["spatial_hash"],
                    "plan": case,
                    "case": case,
                    "issues": [],
                    "error_code": None,
                    "message": "직접 만든 합성 공간을 읽는다. 실제 AI 해석 결과가 아니다.",
                },
            )
        )
        db.commit()
    print(
        "Synthetic fixture created. No external requests or real listing data were used."
    )


if __name__ == "__main__":
    seed()
