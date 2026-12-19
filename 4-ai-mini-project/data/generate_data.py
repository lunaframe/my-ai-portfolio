"""Generate the synthetic class marks dataset (data/student_marks.csv).

All names and marks are fictional. A fixed random seed makes the output
reproducible:  python data/generate_data.py
"""
from __future__ import annotations

import csv
import random
from pathlib import Path

SEED = 42
SUBJECTS = ["Maths", "Physics", "Chemistry", "English", "Computer Science"]

# (student_id, name, target totals in SUBJECTS order, base attendance %)
STUDENTS = [
    ("S001", "Aarav Menon",          [86, 90, 88, 84, 92], 96),  # strong in every subject
    ("S002", "Divya Raman",          [72, 76, 70, 80, 78], 92),
    ("S003", "Karthik Subramanian",  [42, 55, 63, 66, 64], 71),  # weak Maths, low attendance
    ("S004", "Meera Nair",           [74, 70, 72, 82, 76], 94),
    ("S005", "Rohan Iyer",           [68, 38, 46, 66, 70], 62),  # weak Physics/Chemistry, low attendance
    ("S006", "Sneha Pillai",         [66, 64, 70, 72, 68], 88),
    ("S007", "Arjun Krishnan",       [64, 66, 62, 70, 68], 85),  # Physics external marks missing
    ("S008", "Lakshmi Venkat",       [80, 78, 76, 84, 82], 95),
    ("S009", "Vikram Sethu",         [60, 58, 62, 40, 48], 58),  # weak English/CS, low attendance
    ("S010", "Nisha Balan",          [60, 56, 62, 66, 58], 80),
    ("S011", "Pranav Kumar",         [45, 60, 58, 62, 56], 66),  # weak Maths, low attendance
    ("S012", "Anitha Selvam",        [70, 72, 74, 68, 76], 90),
]
MISSING = ("S007", "Physics", "external_marks")


def clip(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def build_rows() -> list[dict]:
    rng = random.Random(SEED)
    rows = []
    for sid, name, targets, att_base in STUDENTS:
        for subject, target in zip(SUBJECTS, targets):
            total = clip(target + rng.gauss(0, 2.5), 0, 100)
            internal = int(clip(round(total * 0.4 + rng.gauss(0, 1.2)), 0, 40))
            external = int(clip(round(total) - internal, 0, 60))
            attendance = round(clip(att_base + rng.gauss(0, 2.5), 0, 100), 1)
            row = {
                "student_id": sid, "name": name, "subject": subject,
                "internal_marks": internal, "external_marks": external,
                "attendance_pct": attendance,
            }
            if (sid, subject) == MISSING[:2]:
                row[MISSING[2]] = ""  # deliberately missing value
            rows.append(row)
    # Sanity checks for the deliberate scenarios
    s001 = [r for r in rows if r["student_id"] == "S001"]
    assert all(r["internal_marks"] + r["external_marks"] >= 75 for r in s001), "S001 must be strong everywhere"
    return rows


def main() -> None:
    out = Path(__file__).parent / "student_marks.csv"
    rows = build_rows()
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=[
            "student_id", "name", "subject", "internal_marks", "external_marks", "attendance_pct"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {out}")


if __name__ == "__main__":
    main()
