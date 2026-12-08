"""Persistent local demonstration listings; never writes the team's production DB."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import hashlib

ROOT = Path(__file__).resolve().parents[3]


def now():
    return datetime.now(timezone.utc).isoformat()


def db_path():
    return Path(
        os.getenv("MOVEHOUSE_DEMO_DB", str(ROOT / "data/private/broker-demo.sqlite3"))
    )


@contextmanager
def database():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=20)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS listings (id TEXT PRIMARY KEY, payload TEXT NOT NULL, analysis_id TEXT, image BLOB, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS analyses (id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
    """)
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def bootstrap():
    seed = Path(__file__).with_name("broker_demo_listings.json")
    if not seed.exists():
        return
    with database() as db:
        for row in json.loads(seed.read_text(encoding="utf-8")):
            db.execute(
                "INSERT OR IGNORE INTO listings VALUES (?,?,NULL,NULL,?)",
                (row["id"], json.dumps(row, ensure_ascii=False), now()),
            )


def listing(plan_id):
    with database() as db:
        row = db.execute(
            "SELECT payload,analysis_id,updated_at FROM listings WHERE id=?", (plan_id,)
        ).fetchone()
    if not row:
        return None
    return dict(json.loads(row[0]), analysis_id=row[1], updated_at=row[2])


def listings():
    bootstrap()
    with database() as db:
        ids = [r[0] for r in db.execute("SELECT id FROM listings ORDER BY id")]
    return [listing(id) for id in ids]


def save_listing(data, image=None):
    """An image revision invalidates the current analysis atomically, retaining old immutable analyses."""
    with database() as db:
        old = db.execute(
            "SELECT image,analysis_id FROM listings WHERE id=?", (data["id"],)
        ).fetchone()
        changed = image is not None and (old is None or old[0] != image)
        db.execute(
            "INSERT OR REPLACE INTO listings VALUES (?,?,?,?,?)",
            (
                data["id"],
                json.dumps(data, ensure_ascii=False),
                None if changed or old is None else old[1],
                image if image is not None else old[0] if old else None,
                now(),
            ),
        )
    return listing(data["id"])


def image_bytes(plan_id):
    with database() as db:
        row = db.execute("SELECT image FROM listings WHERE id=?", (plan_id,)).fetchone()
    if row and row[0]:
        return bytes(row[0])
    path = ROOT / "backend/data/activity" / (plan_id + ".png")
    return path.read_bytes() if path.exists() else None


def complete(job):
    if job["status"] != "ready":
        raise ValueError("only validated analyses can be published")
    public = {
        k: v
        for k, v in job.items()
        if k
        not in ("deadline", "request_id", "extraction", "initial_extraction", "persist")
    }
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT image FROM listings WHERE id=?", (job["plan_id"],)
        ).fetchone()
        if row is None:
            raise ValueError("listing no longer exists")
        source = ROOT / "backend/data/activity" / (job["plan_id"] + ".png")
        current = (
            bytes(row[0])
            if row[0]
            else source.read_bytes()
            if source.exists()
            else None
        )
        if (
            current is None
            or hashlib.sha256(current).hexdigest() != job["image_sha256"]
        ):
            raise ValueError("image changed during analysis")
        db.execute(
            "INSERT OR REPLACE INTO analyses VALUES (?,?,?)",
            (
                job["analysis_id"],
                job["plan_id"],
                json.dumps(public, ensure_ascii=False),
            ),
        )
        db.execute(
            "UPDATE listings SET analysis_id=?,updated_at=? WHERE id=?",
            (job["analysis_id"], now(), job["plan_id"]),
        )


def analysis(analysis_id):
    with database() as db:
        row = db.execute(
            "SELECT payload FROM analyses WHERE id=?", (analysis_id,)
        ).fetchone()
    return json.loads(row[0]) if row else None


def setting(name, value=None):
    with database() as db:
        if value is not None:
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES (?,?)",
                (name, json.dumps(value, ensure_ascii=False)),
            )
        row = db.execute("SELECT payload FROM settings WHERE id=?", (name,)).fetchone()
    return json.loads(row[0]) if row else None
