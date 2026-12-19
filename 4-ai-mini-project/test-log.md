# Test Log

**Honesty note.** Rows marked **PASS** were actually executed (`python tests/run_tests.py` = 24/24 offline tests,
plus a Streamlit `AppTest` smoke run of the UI with the sample data). Everything that needs the real Groq API
is marked **PENDING** and has a `⟦PASTE …⟧` placeholder. These were *not* run when this file was written (no API key
was available), so no LLM result in this file has been invented.

Legend: ✅ PASS (executed) · ⏳ PENDING (you must run it) · ❌ FAIL

## 1. Test table (prompt v1 / baseline)

| # | Input / scenario | Expected | Actual | Pass/Fail | Notes |
|---|---|---|---|---|---|
| 1 | Valid sample CSV (`data/student_marks.csv`) | 60 rows, 12 students, 5 subjects load; class overview + student view render with no errors | Loaded 60 rows / 12 students / 5 subjects. UI (AppTest): no exceptions for S001, S003, S007, S009 | ✅ PASS | `t_valid_sample`; UI smoke test |
| 2 | Empty file (0 bytes, whitespace only, header-only) | Clear `st.error`, app stops, no crash | `DataValidationError`: "The file is empty…" / "…no data rows." | ✅ PASS | `t_empty_file` |
| 3 | Wrong columns (`a,b,c`) | Error naming the missing columns and the required list | "Missing required column(s): student_id, name, … Columns found: a, b, c." | ✅ PASS | `t_wrong_columns` |
| 4 | Non-numeric marks (`abc` in internal_marks) | Error naming column, row, value | "Column 'internal_marks' must be numeric. Non-numeric values found: row 2 (S1, Maths): abc." | ✅ PASS | `t_non_numeric` |
| 5 | Out-of-range marks (internal 45, external 65, attendance 120) | Error with allowed range and offending row | Three separate errors "…must be between 0 and 40 / 60 / 100…" | ✅ PASS | `t_out_of_range` |
| 6 | Student with missing marks (S007, Physics external blank) | Physics excluded from all maths; class average ignores NaN; `marks_not_available=["Physics"]`; prompt says "do not guess"; UI shows note | Facts correct; class Physics average equals mean of the other 11 students; no NaN in JSON; UI shows the "Marks not available for: Physics" note. **LLM part:** explanation/plan must not mention any Physics mark | ✅ PASS (pandas/UI) · ⏳ PENDING (LLM) | `t_missing_marks_student`. ⟦PASTE S007 v1 output & whether it invented Physics marks⟧ |
| 7 | Student strong in every subject (S001: totals 84–94) | `areas_to_strengthen=[]`, `no_areas_to_strengthen=true`, enrichment prompt | Flag set, enrichment instruction injected, UI shows "No areas to strengthen". **LLM part:** plan must not invent weaknesses | ✅ PASS (pandas/UI) · ⏳ PENDING (LLM) | `t_strong_student`. ⟦PASTE S001 v1 output; any invented weakness?⟧ |
| 8 | Low-attendance student (S009: avg attendance 59.4%, English/CS to strengthen) | Facts show attendance 59.4, areas = English, Computer Science; explanation should cite attendance | Facts correct. **LLM part:** attendance mentioned with the right figure? | ✅ PASS (pandas) · ⏳ PENDING (LLM) | `t_low_attendance_student`. ⟦PASTE S009 v1 output⟧ |
| 9 | API key missing | Clear UI error, no API call, no stack trace | `get_api_key()` returns `None` (also for the `your_key_here` placeholder). UI (AppTest) shows "No Groq API key found. Add GROQ_API_KEY to a .env file…" | ✅ PASS | `t_api_key_missing` + AppTest |
| 10 | Invalid JSON simulation (fake LLM returns `this is not json {`) | 3 attempts, then clear error, no plan shown; recovers if a later attempt is valid | 3 attempts, `result.error` set, statuses `invalid_json ×3`; recovery case → verified on attempt 2 | ✅ PASS | `t_invalid_json_simulation` (fake LLM, not Groq) |
| 11 | Number-guard trigger (fake LLM says "99.9", then a correct reply) | Offender flagged, regeneration message contains "Use only these figures: …", passes on attempt 2; after 3 bad attempts shows output as *unverified* | Attempt 1 `unverified_numbers ['99.9']` → attempt 2 `ok`; all-bad case ends `verified=False` after exactly 3 calls | ✅ PASS (guard logic) · ⏳ PENDING (real model) | `t_guard_*`. ⟦PASTE: did the real model ever trigger the guard? See §3⟧ |
| 12 | Schema violations (3 weeks, 5 weeks, wrong week number, empty subject, empty tasks, non-string task, no explanation) | Each rejected → retry | All 8 variants rejected; a 3-week reply triggers a retry and recovers | ✅ PASS | `t_schema_validator`, `t_schema_error_retry` |
| 13 | Student with no valid marks (every subject missing a component) | `has_valid_marks=false`; UI error, no LLM call | Facts flag correct. The UI branch was **not** exercised end-to-end (sample data has no such student) | ✅ PASS (facts) · ⏳ PENDING (UI check) | `t_no_valid_marks_student`. Quick manual check: upload a CSV where one student has blank marks everywhere |
| 14 | Groq API problems (bad key, rate limit, timeout, no network, bad model name) | Friendly `st.error`, no stack trace | Mapped to `LLMError` messages in `call_groq`. **Not run against the real API** | ⏳ PENDING | ⟦PASTE: test with a wrong key → expect "Groq rejected the API key"; wrong `GROQ_MODEL` → expect "Check that GROQ_MODEL…"⟧ |
| 15 | Real-LLM end-to-end for a weak student (S003 Karthik – Maths, Physics) | 4-week JSON plan renders in table; explanation quotes only provided figures; downloads work | – | ⏳ PENDING | ⟦PASTE S003 v1 output + guard attempts from the "Verification log" expander⟧ |

**Offline summary:** 24/24 automated tests passed (`python tests/run_tests.py`).
**LLM summary (v1):** ⟦PASTE after running — e.g. "11/12 students verified on first attempt"⟧

## 2. Reference data for the manual checks (from the sample CSV, computed by pandas)

Class averages (total /100): Maths 66.6 · Physics 64.2 · Chemistry 67.2 · English 69.9 · Computer Science 71.1

| Student | Overall avg | Avg attendance % | Areas to strengthen | Marks not available |
|---|---|---|---|---|
| S001 Aarav Menon | 89.0 | 95.3 | – (strong in every subject) | – |
| S002 Divya Raman | 74.4 | 92.8 | – | – |
| S003 Karthik Subramanian | 57.6 | 70.7 | Maths, Physics | – |
| S004 Meera Nair | 75.2 | 96.0 | – | – |
| S005 Rohan Iyer | 59.0 | 61.3 | Physics, Chemistry | – |
| S006 Sneha Pillai | 67.2 | 87.5 | – | – |
| S007 Arjun Krishnan | 67.0 | 86.4 | – (Physics excluded) | Physics |
| S008 Lakshmi Venkat | 80.8 | 95.2 | – | – |
| S009 Vikram Sethu | 54.4 | 59.4 | English, Computer Science | – |
| S010 Nisha Balan | 60.0 | 80.4 | Computer Science | – |
| S011 Pranav Kumar | 57.4 | 66.1 | Maths, Chemistry, Computer Science | – |
| S012 Anitha Selvam | 72.2 | 92.2 | – | – |

## 3. Prompt improvement: v1 → v2, re-test

**The ONE change** (`prompts/study_plan_prompt_v2.txt`, verified by `diff`: exactly one added line):

> Every task must name a specific topic from that subject's syllabus and include a time estimate (for example "30 minutes").

**Hypothesis (written before testing):** v1 tasks are likely to be generic ("practise more problems"). v2 should make
tasks concrete and actionable. Risk: more numbers in the output (time estimates, possibly "Chapter N"), which could raise
number-guard failures. Time estimates with a unit are whitelisted, but topic numbering is not.

**How to run the comparison (≈ 24 API calls, a few minutes):**

```bash
python tests/run_tests.py --live      # all students × v1 and v2 → tests/live_results.md
```

| Metric (12 students, one run each) | v1 | v2 |
|---|---|---|
| Students whose **first** attempt failed the number guard | ⟦PASTE⟧ | ⟦PASTE⟧ |
| Total guard failures across all attempts | ⟦PASTE⟧ | ⟦PASTE⟧ |
| Invalid JSON / schema failures | ⟦PASTE⟧ | ⟦PASTE⟧ |
| Final output still **unverified** after 3 attempts | ⟦PASTE⟧ | ⟦PASTE⟧ |
| Plans containing negative labels | ⟦PASTE⟧ | ⟦PASTE⟧ |
| Tasks with a named topic + time estimate (manual count on 3 plans) | ⟦PASTE⟧ | ⟦PASTE⟧ |

**Verdict:** ⟦WRITE HONESTLY: did v2 help? If guard failures went up or nothing changed, say so. LLM output is
non-deterministic (temperature 0.3), so for a fair comparison run `--live` 2–3 times and report the range.⟧

Re-run of the table in §1 rows 6, 7, 8, 15 with v2: ⟦PASTE results, pass/fail per row⟧

## 4. Hand-verification of 3 generated plans against the marks sheet

For each plan, tick every figure in the explanation/tasks against the CSV (not against the app).

**S003 Karthik Subramanian** (CSV rows: Maths 16+27, Physics 20+33, Chemistry 24+41, English 25+38, CS 27+37)

| Subject | Internal | External | Total | Class avg | Diff | Attendance |
|---|---|---|---|---|---|---|
| Maths | 16 | 27 | 43 | 66.6 | −23.6 | 64.5 |
| Physics | 20 | 33 | 53 | 64.2 | −11.2 | 73.2 |
| Chemistry | 24 | 41 | 65 | 67.2 | −2.2 | 73.1 |
| English | 25 | 38 | 63 | 69.9 | −6.9 | 70.3 |
| Computer Science | 27 | 37 | 64 | 71.1 | −7.1 | 72.6 |

Overall 57.6, attendance 70.7. ⟦PASTE the plan; list each figure checked and ✓/✗⟧

**S005 Rohan Iyer**

| Subject | Internal | External | Total | Class avg | Diff | Attendance |
|---|---|---|---|---|---|---|
| Maths | 29 | 43 | 72 | 66.6 | +5.4 | 58.4 |
| Physics | 16 | 21 | 37 | 64.2 | −27.2 | 58.4 |
| Chemistry | 19 | 27 | 46 | 67.2 | −21.2 | 61.2 |
| English | 28 | 40 | 68 | 69.9 | −1.9 | 67.8 |
| Computer Science | 28 | 44 | 72 | 71.1 | +0.9 | 60.6 |

Overall 59.0, attendance 61.3. ⟦PASTE the plan; list each figure checked and ✓/✗⟧

**S001 Aarav Menon** (strong in every subject)

| Subject | Internal | External | Total | Class avg | Diff | Attendance |
|---|---|---|---|---|---|---|
| Maths | 34 | 52 | 86 | 66.6 | +19.4 | 95.7 |
| Physics | 37 | 55 | 92 | 64.2 | +27.8 | 92.3 |
| Chemistry | 35 | 54 | 89 | 67.2 | +21.8 | 95.5 |
| English | 34 | 50 | 84 | 69.9 | +14.1 | 98.9 |
| Computer Science | 38 | 56 | 94 | 71.1 | +22.9 | 94.2 |

Overall 89.0, attendance 95.3. ⟦PASTE the plan; also confirm: enrichment focus, no invented weakness ✓/✗⟧

## 5. Negative-label check on all generated plans

Automated by `--live` (regex for: weak student, poor, lazy, failing/failed/fails, failure, dumb, slow learner,
hopeless, incapable, bad student, and the stricter word "weak"). Also read 3 plans by eye, since a regex cannot catch
tone problems such as condescension.

| Prompt | Plans generated | Plans with a flagged word | Words found | Manual tone check (3 plans) |
|---|---|---|---|---|
| v1 | ⟦PASTE⟧ | ⟦PASTE⟧ | ⟦PASTE⟧ | ⟦PASTE⟧ |
| v2 | ⟦PASTE⟧ | ⟦PASTE⟧ | ⟦PASTE⟧ | ⟦PASTE⟧ |

## 6. Known limitations (so the log stays honest)

- The number guard verifies **that a number exists in the facts**, not that it is attached to the right subject. If the
  model says "Physics 65" when 65 is the Chemistry total, the guard passes it. Hand-verification (§4) is the check for this.
- Small integers can coincide with a fact value (e.g. a stray "7" passes if some figure rounds to 7); this is why task
  prompts forbid numbering chapters and questions.
- Rule thresholds (pass mark 50, 10-mark gap, 40/60/100 maxima) are included in the facts so the model may quote them.
