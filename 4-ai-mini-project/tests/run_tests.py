"""Automated tests for the Student Performance Insight Assistant.

Offline tests (pandas logic, validators, number guard, retry logic with a fake LLM):
    python tests/run_tests.py

Live LLM tests (needs GROQ_API_KEY; calls Groq for all students x both prompt versions):
    python tests/run_tests.py --live            # writes tests/live_results.md

The live mode fills the "PASTE LLM RESULTS HERE" placeholders in test-log.md for you:
it reports number-guard failures per prompt version and negative-label hits.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

import app  # noqa: E402

SAMPLE = (ROOT / "data" / "student_marks.csv").read_bytes()
HEADER = "student_id,name,subject,internal_marks,external_marks,attendance_pct\n"

# Words/phrases that must never be used to describe a student (Responsible-AI check).
NEGATIVE_PATTERN = re.compile(
    r"\b(weak student|poor|poorly|lazy|failing|failed|fails|failure|dumb|slow learner|hopeless|"
    r"incapable|bad student|weak)\b", re.I)


def scan_negative_labels(text: str) -> list[str]:
    """Return negative labels found in `text` (case-insensitive)."""
    return sorted({m.group(0).lower() for m in NEGATIVE_PATTERN.finditer(text)})


def _expect_validation_error(csv_text: bytes, must_contain: str) -> None:
    try:
        app.load_and_validate(csv_text)
    except app.DataValidationError as exc:
        assert must_contain.lower() in str(exc).lower(), f"unexpected message: {exc}"
        return
    raise AssertionError("expected DataValidationError but none was raised")


def _facts():
    df = app.load_and_validate(SAMPLE)
    return df, *app.compute_facts(df)


def _good_plan(explanation: str, subject: str = "Maths") -> str:
    return json.dumps({
        "explanation": explanation,
        "plan": [{"week": w, "focus_subject": subject, "tasks": ["Revise key topics for 30 minutes", "Practise 10 questions"]}
                 for w in (1, 2, 3, 4)]})


class FakeLLM:
    """Returns canned replies in order (repeats the last one)."""
    def __init__(self, *replies: str):
        self.replies, self.calls = list(replies), 0

    def __call__(self, messages):
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return reply


# ----------------------------------------------------------------------- tests
def t_valid_sample():
    df = app.load_and_validate(SAMPLE)
    assert len(df) == 60 and df["student_id"].nunique() == 12 and df["subject"].nunique() == 5


def t_empty_file():
    _expect_validation_error(b"", "empty")
    _expect_validation_error(b"   \n  ", "empty")
    _expect_validation_error(HEADER.encode(), "no data rows")


def t_wrong_columns():
    _expect_validation_error(b"a,b,c\n1,2,3\n", "missing required column")


def t_non_numeric():
    _expect_validation_error((HEADER + "S1,Test,Maths,abc,40,90\n").encode(), "must be numeric")


def t_out_of_range():
    _expect_validation_error((HEADER + "S1,Test,Maths,45,40,90\n").encode(), "between 0 and 40")
    _expect_validation_error((HEADER + "S1,Test,Maths,20,65,90\n").encode(), "between 0 and 60")
    _expect_validation_error((HEADER + "S1,Test,Maths,20,40,120\n").encode(), "between 0 and 100")


def t_duplicates():
    _expect_validation_error((HEADER + "S1,T,Maths,20,40,90\nS1,T,Maths,21,41,90\n").encode(), "duplicate")


def t_missing_marks_student():
    df, data, class_avg, facts = _facts()
    f = facts["S007"]
    assert f["marks_not_available"] == ["Physics"]
    assert all(s["subject"] != "Physics" for s in f["subjects"])
    row = data[(data.student_id == "S007") & (data.subject == "Physics")].iloc[0]
    assert pd.isna(row["total_marks"])
    others = data[(data.subject == "Physics") & data.student_id.ne("S007")]["total_marks"].mean()
    assert abs(class_avg["Physics"] - others) < 1e-9, "class average must ignore NaN"
    json.dumps(f, allow_nan=False)  # no NaN leaks into the prompt
    prompt = app.build_prompt(f)[1]["content"]
    assert "Physics" in prompt and "Do not guess" in prompt


def t_strong_student():
    _, data, _, facts = _facts()
    f = facts["S001"]
    assert f["areas_to_strengthen"] == [] and f["no_areas_to_strengthen"] is True
    assert all(s["total_marks"] >= 75 for s in f["subjects"])
    prompt = app.build_prompt(f)[1]["content"]
    assert "NO areas to strengthen" in prompt and "Do NOT invent weaknesses" in prompt


def t_low_attendance_student():
    _, _, _, facts = _facts()
    f = facts["S009"]
    assert f["average_attendance_pct"] < 70
    assert {"English", "Computer Science"} <= set(f["areas_to_strengthen"])
    assert f["lowest_scoring_subject"] == "English"


def t_pandas_matches_independent_calc():
    """Recompute S003 and class averages with the csv module and compare with the app."""
    rows = list(csv.DictReader(SAMPLE.decode().splitlines()))
    _, _, class_avg, facts = _facts()
    maths = [int(r["internal_marks"]) + int(r["external_marks"]) for r in rows if r["subject"] == "Maths"]
    assert abs(class_avg["Maths"] - sum(maths) / len(maths)) < 1e-9
    s003 = {r["subject"]: int(r["internal_marks"]) + int(r["external_marks"]) for r in rows if r["student_id"] == "S003"}
    got = {s["subject"]: s["total_marks"] for s in facts["S003"]["subjects"]}
    assert got == {k: float(v) for k, v in s003.items()}
    assert abs(facts["S003"]["overall_average"] - round(sum(s003.values()) / 5, 1)) < 1e-9
    assert "Maths" in facts["S003"]["areas_to_strengthen"]


def t_weak_rule_boundaries():
    """Rule: total < 50 OR more than 10 marks below class average (exactly 10 below is NOT flagged)."""
    rows = [  # student, subject, internal, external -> total
        ("P", "Maths", 20, 40), ("Q", "Maths", 30, 50),            # P=60 avg=70 -> exactly 10 below: not flagged
        ("P", "Physics", 20, 40), ("Q", "Physics", 30, 50), ("R", "Physics", 30, 50),  # P=60 avg=73.3 -> flagged (gap)
        ("P", "Chemistry", 20, 29), ("Q", "Chemistry", 20, 29),    # 49 < 50 -> flagged (pass-mark rule)
        ("P", "English", 20, 30), ("Q", "English", 20, 30),        # exactly 50, avg 50 -> not flagged
    ]
    body = "".join(f"{s},{s}name,{sub},{i},{e},90\n" for s, sub, i, e in rows)
    _, _, facts = app.compute_facts(app.load_and_validate((HEADER + body).encode()))
    assert facts["P"]["areas_to_strengthen"] == ["Physics", "Chemistry"], facts["P"]["areas_to_strengthen"]
    assert facts["Q"]["areas_to_strengthen"] == ["Chemistry"], facts["Q"]["areas_to_strengthen"]
    assert facts["R"]["areas_to_strengthen"] == []


def t_no_valid_marks_student():
    csv_bytes = (HEADER + "X1,Xena,Maths,,,90\nX1,Xena,Physics,10,,90\nY1,Yan,Maths,20,30,90\nY1,Yan,Physics,20,30,90\n").encode()
    _, _, facts = app.compute_facts(app.load_and_validate(csv_bytes))
    assert facts["X1"]["has_valid_marks"] is False and facts["X1"]["subjects"] == []


def t_all_students_json_safe():
    _, _, _, facts = _facts()
    for sid, f in facts.items():
        json.dumps(f, allow_nan=False)
        assert "student_id" not in json.dumps(f) and sid not in json.dumps(f)


def t_api_key_missing():
    saved = {k: os.environ.pop(k, None) for k in ("GROQ_API_KEY",)}
    try:
        app.load_dotenv = lambda *a, **k: None  # ignore any local .env during the test
        assert app.get_api_key() is None
        os.environ["GROQ_API_KEY"] = "your_key_here"
        assert app.get_api_key() is None, "placeholder must count as missing"
        os.environ["GROQ_API_KEY"] = "gsk_real"
        assert app.get_api_key() == "gsk_real"
    finally:
        os.environ.pop("GROQ_API_KEY", None)
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v


def t_schema_validator():
    ok = json.loads(_good_plan("Fine."))
    assert app.validate_plan_schema(ok) == []
    bad_cases = {
        "3 weeks": {**ok, "plan": ok["plan"][:3]},
        "5 weeks": {**ok, "plan": ok["plan"] + [ok["plan"][0]]},
        "wrong week number": {**ok, "plan": [{**ok["plan"][0], "week": 2}] + ok["plan"][1:]},
        "empty subject": {**ok, "plan": [{**ok["plan"][0], "focus_subject": " "}] + ok["plan"][1:]},
        "empty tasks": {**ok, "plan": [{**ok["plan"][0], "tasks": []}] + ok["plan"][1:]},
        "non-string task": {**ok, "plan": [{**ok["plan"][0], "tasks": [5]}] + ok["plan"][1:]},
        "no explanation": {"plan": ok["plan"]},
        "not an object": [1, 2],
    }
    for name, case in bad_cases.items():
        assert app.validate_plan_schema(case), f"schema validator accepted: {name}"


def t_number_extraction():
    _, _, _, facts = _facts()
    allowed = app.allowed_number_set(facts["S003"])
    maths = facts["S003"]["subjects"][0]
    total = maths["total_marks"]
    f = lambda text: app.find_unverified_numbers(text, allowed)  # noqa: E731
    assert f(f"Maths total is {total:g}, class average {maths['class_average']}.") == []
    assert f(f"Maths total is {round(total)}.") == []                        # rounded variant
    assert f("Maths total is 99.9.") == ["99.9"]                             # invented
    assert f("Do 30 minutes daily, 2 sessions, 10-15 questions, 2 hours.") == []   # unit whitelist
    assert f("In Week 2 and weeks 1-2, plan a 4-week revision.") == []        # week whitelist
    unused = [str(n) for n in (7, 8, 9, 12, 13, 77, 88, 99) if float(n) not in allowed][:2]
    assert len(unused) == 2
    assert f(f"Solve Question {unused[0]} from Chapter {unused[1]}") == unused  # unit-less numbers flagged
    assert f(f"Attendance of {facts['S003']['average_attendance_pct']}% needs care") == []


def t_guard_retry_then_pass():
    _, _, _, facts = _facts()
    f = facts["S003"]
    total = f["subjects"][0]["total_marks"]
    bad = _good_plan("Maths total is 99.9 which is low.")
    good = _good_plan(f"Maths total is {total:g} out of 100.")
    seen = []
    llm = FakeLLM(bad, good)
    res = app.generate_validated_plan(f, "v1", llm, on_attempt=lambda r, retry: seen.append((r.status, r.offending_numbers, retry)))
    assert res.verified and llm.calls == 2
    assert seen == [("unverified_numbers", ["99.9"], True)]
    assert [a.status for a in res.attempts] == ["unverified_numbers", "ok"]


def t_guard_gives_up_after_three():
    _, _, _, facts = _facts()
    llm = FakeLLM(_good_plan("Maths total is 99.9."))
    res = app.generate_validated_plan(facts["S003"], "v1", llm)
    assert llm.calls == 3 and res.verified is False and res.error is None and res.plan
    assert all(a.status == "unverified_numbers" for a in res.attempts)


def t_regeneration_message_contains_figures():
    _, _, _, facts = _facts()
    captured = []

    def llm(messages):
        captured.append(messages)
        return _good_plan("Maths total is 99.9.") if len(captured) == 1 else _good_plan("Fine.")
    app.generate_validated_plan(facts["S003"], "v1", llm)
    assert "Use only these figures:" in captured[1][-1]["content"] and "99.9" in captured[1][-1]["content"]


def t_invalid_json_simulation():
    _, _, _, facts = _facts()
    llm = FakeLLM("this is not json {")
    res = app.generate_validated_plan(facts["S003"], "v1", llm)
    assert llm.calls == 3 and res.plan == [] and res.error
    assert [a.status for a in res.attempts] == ["invalid_json"] * 3
    # recovers when a later attempt is valid
    res = app.generate_validated_plan(facts["S003"], "v1", FakeLLM("nope", _good_plan("Fine.")))
    assert res.verified and [a.status for a in res.attempts] == ["invalid_json", "ok"]


def t_schema_error_retry():
    _, _, _, facts = _facts()
    three_weeks = json.loads(_good_plan("Fine."))
    three_weeks["plan"] = three_weeks["plan"][:3]
    res = app.generate_validated_plan(facts["S003"], "v1", FakeLLM(json.dumps(three_weeks), _good_plan("Fine.")))
    assert res.verified and res.attempts[0].status == "schema_error"


def t_prompts_load_and_v2_differs_by_one_line():
    v1 = app.load_prompt("study_plan_prompt.txt").splitlines()
    v2 = app.load_prompt("study_plan_prompt_v2.txt").splitlines()
    assert len(v2) == len(v1) + 1 and [l for l in v2 if l not in v1] and len([l for l in v2 if l not in v1]) == 1
    _, _, _, facts = _facts()
    msgs = app.build_prompt(facts["S003"], "v2")
    assert "Use ONLY the numbers" in msgs[0]["content"] and "time estimate" in msgs[1]["content"]
    assert "{" not in msgs[1]["content"].replace('{\n', '').split("FACTS")[0]  # placeholders replaced


def t_negative_label_scanner():
    assert scan_negative_labels("A weak student who is lazy") == ["lazy", "weak student"]
    assert scan_negative_labels("A weak subject") == ["weak"]
    assert scan_negative_labels("Areas to strengthen and steady growth") == []


def t_downloads():
    res = app.PlanResult(explanation="Because.", plan=json.loads(_good_plan("x"))["plan"], verified=True)
    frame = pd.read_csv(__import__("io").StringIO(app.plan_to_csv(res.plan)))
    assert list(frame.columns) == ["week", "focus_subject", "tasks"] and len(frame) == 4
    assert "Because." in app.plan_to_txt("Test", res)
    assert "<script>" not in app.plan_table_html([{"week": 1, "focus_subject": "<script>", "tasks": ["<b>"]}])


TESTS = [(n[2:], fn) for n, fn in sorted(globals().items()) if n.startswith("t_") and callable(fn)]


def run_offline() -> int:
    failures = 0
    print(f"{'#':>2}  {'test':<45} result")
    for i, (name, fn) in enumerate(TESTS, 1):
        try:
            fn()
            print(f"{i:>2}  {name:<45} PASS")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"{i:>2}  {name:<45} FAIL  -> {type(exc).__name__}: {exc}")
    print(f"\n{len(TESTS) - failures}/{len(TESTS)} passed")
    return failures


def _generate_with_retry(facts, version, caller, max_waits=6, wait_s=25):
    """generate_validated_plan, waiting and retrying when Groq's free-tier rate limit is hit."""
    for attempt in range(max_waits + 1):
        try:
            return app.generate_validated_plan(facts, version, caller)
        except app.LLMError as exc:
            if "rate limit" in str(exc).lower() and attempt < max_waits:
                print(f"   rate limited, waiting {wait_s}s (retry {attempt + 1}/{max_waits})...")
                time.sleep(wait_s)
                continue
            raise


def run_live(versions=("v1", "v2")) -> int:
    """Run every student through each prompt version against the real Groq API.

    Usage: --live            both versions
           --live v2         only v2 (e.g. to re-run after a failure)
    Rate limits are retried automatically; students that still fail are listed as API errors
    and are NOT counted in the totals (so a fair comparison needs 12 students per version).
    """
    key = app.get_api_key()
    if not key:
        print("GROQ_API_KEY is not set (.env or environment). Cannot run live tests.")
        return 1
    caller = app.make_groq_caller(key, app.get_model())
    _, _, _, facts_by_student = _facts()
    lines = [f"# Live LLM results (model: {app.get_model()})", ""]
    lines.append("| Prompt | Students completed | API errors (excluded) | 1st-attempt guard failures | "
                 "Total guard failures (all attempts) | JSON/schema failures | Ended unverified | Negative-label hits |")
    lines.append("|---|---|---|---|---|---|---|---|")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    plans_dir = ROOT / "tests" / f"live_plans_{stamp}"
    plans_dir.mkdir(parents=True, exist_ok=True)
    detail = ["", "## Per-student detail", "",
              "| Student | Prompt | Attempts | Statuses | Offending numbers | Verified | Negative labels |",
              "|---|---|---|---|---|---|---|"]
    for version in versions:
        first_fail = total_fail = struct_fail = unverified = neg = done = errors = 0
        for sid, facts in facts_by_student.items():
            if not facts["has_valid_marks"]:
                continue
            try:
                res = _generate_with_retry(facts, version, caller)
            except app.LLMError as exc:
                errors += 1
                print(f"{sid} {version}: API error: {exc}")
                detail.append(f"| {sid} | {version} | - | API error: {exc} | - | - | - |")
                continue
            done += 1
            statuses = [a.status for a in res.attempts]
            first_fail += statuses[0] == "unverified_numbers"
            total_fail += statuses.count("unverified_numbers")
            struct_fail += sum(s in ("invalid_json", "schema_error") for s in statuses)
            unverified += (not res.verified)
            labels = scan_negative_labels(res.explanation + " " + " ".join(t for p in res.plan for t in p["tasks"])) if res.plan else []
            neg += bool(labels)
            offenders = sorted({x for a in res.attempts for x in a.offending_numbers})
            full_text = res.explanation + "\n" + "\n".join(t for p in res.plan for t in p["tasks"]) if res.plan else ""
            context = [ln.strip() for ln in re.split(r"(?<=[.!?])\s+|\n", full_text) if scan_negative_labels(ln)]
            (plans_dir / f"{sid}_{version}.json").write_text(json.dumps({
                "student": facts["student_name"], "prompt_version": version, "model": app.get_model(),
                "attempt_statuses": statuses, "verified": res.verified, "negative_label_sentences": context,
                "explanation": res.explanation, "plan": res.plan}, indent=2, ensure_ascii=False), encoding="utf-8")
            detail.append(f"| {sid} {facts['student_name']} | {version} | {len(statuses)} | {', '.join(statuses)} | "
                          f"{', '.join(offenders) or '-'} | {res.verified} | {', '.join(labels) or '-'} |")
            print(f"{sid} {version}: {statuses} offenders={offenders} verified={res.verified} labels={labels}")
            time.sleep(4)  # stay under the free-tier tokens-per-minute limit
        lines.append(f"| {version} | {done} | {errors} | {first_fail} | {total_fail} | {struct_fail} | {unverified} | {neg} |")
    out = ROOT / "tests" / f"live_results_{stamp}.md"
    out.write_text("\n".join(lines + detail) + "\n", encoding="utf-8")
    print(f"\nWrote {out}\nPlans saved in {plans_dir}  (read these for the hand-check and tone check)")
    return 0


if __name__ == "__main__":
    if "--live" in sys.argv:
        picked = tuple(a for a in sys.argv[sys.argv.index("--live") + 1:] if a in app.PROMPT_FILES)
        sys.exit(run_live(picked or ("v1", "v2")))
    sys.exit(1 if run_offline() else 0)
