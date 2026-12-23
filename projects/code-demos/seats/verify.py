"""Run the synthetic seating example in a fresh in-memory SQLite database."""
from pathlib import Path
import sqlite3

db = sqlite3.connect(":memory:")
db.executescript(Path(__file__).with_name("check_seats.sql").read_text(encoding="utf-8"))
pairs = db.execute("SELECT * FROM review_pairs ORDER BY exam, left_id").fetchall()
assert pairs == [(1, 1, 2, 1, 0), (1, 5, 6, 0, 1)]
for duplicate in [(1, 7, 1, 1, "D"), (1, 2, 3, 1, "B")]:
    try:
        db.execute("INSERT INTO seats VALUES (?, ?, ?, ?, ?)", duplicate)
    except sqlite3.IntegrityError:
        continue
    raise AssertionError("Unexpected duplicate assignment")
db.close()
print("Review pairs:", pairs)
print("Duplicate seat and duplicate student blocked.")
