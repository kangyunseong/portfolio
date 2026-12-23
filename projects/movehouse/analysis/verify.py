"""Recompute the paired comparisons from the synthetic route summary."""
import csv
import sqlite3
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    with (HERE / "layouts.csv").open(encoding="utf-8", newline="") as f:
        data = list(csv.DictReader(f))
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE layouts (
        x_cm INTEGER, y_cm INTEGER, desk_deg INTEGER CHECK(desk_deg IN (0,90)),
        status TEXT, distance_cm REAL, turn_deg REAL,
        PRIMARY KEY(x_cm, y_cm, desk_deg)
    )""")
    db.executemany("""INSERT INTO layouts VALUES (
        :x_cm, :y_cm, :desk_deg, :status,
        NULLIF(:distance_cm, ''), NULLIF(:turn_deg, '')
    )""", data)
    pairs = db.execute((HERE / "compare.sql").read_text(encoding="utf-8")).fetchall()
    db.close()
    status = Counter(row["status"] for row in data)
    assert status == {"reachable": 50, "blocked": 4, "unknown": 2}
    assert len(pairs) == 25
    changes = Counter()
    for x, y, distance, turn in pairs:
        if not distance and not turn:
            changes["unchanged"] += 1
        elif not turn:
            changes["distance_only"] += 1
        elif distance < 0 and turn < 0:
            changes["both_decrease"] += 1
        elif distance < 0 and turn > 0:
            changes["shorter_more_turning"] += 1
            print(f"({x}, {y}) change: {distance:+.1f} cm, {turn:+.0f} deg")
        else:
            raise ValueError((x, y, distance, turn))
    assert (300, 450, -44.9, 135.0) in pairs
    assert changes == {"unchanged": 14, "distance_only": 9,
                       "both_decrease": 1, "shorter_more_turning": 1}
    print(f"{len(data)} layouts, {len(pairs)} matched pairs", dict(changes))


if __name__ == "__main__":
    main()
