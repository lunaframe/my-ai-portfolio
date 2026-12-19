# 📊 Student Performance Insight Assistant

T.I.M.E. Generative AI mini-project **AI-01** · Streamlit + Pandas + Groq

**Live app:** ⟦PASTE YOUR STREAMLIT COMMUNITY CLOUD LINK HERE⟧

## Problem

Teachers have class marks in spreadsheets but little time to turn them into personal guidance for each student.
This app lets a teacher upload a marks CSV, see which subjects a student needs to strengthen (computed by pandas),
and get an AI-written **4-week study plan** plus a **plain-language explanation**, with every number in the AI's
text checked against the pandas-computed figures.

## Dataset

`data/student_marks.csv` is **fully synthetic** (fictional names, random marks). It is created by
`data/generate_data.py` with a fixed seed (`42`), so it can be regenerated exactly.

- 12 students × 5 subjects (Maths, Physics, Chemistry, English, Computer Science) = 60 rows
- Columns: `student_id, name, subject, internal_marks (0-40), external_marks (0-60), attendance_pct (0-100)`
- Deliberate scenarios: **S001** strong in every subject (all totals ≥ 84) · **S007** has a missing Physics external
  mark · **S003, S005, S009, S011** have weak subjects with low attendance.

## AI workflow

```
 CSV upload / sample data
          │
          ▼
 load_and_validate ──(invalid)──► st.error + stop
          │ valid
          ▼
 compute_facts (pandas ONLY)
   total = internal + external (NaN if either missing)
   class average per subject (NaN ignored)
   weakest subject, areas to strengthen: total < 50 OR > 10 below class average
   overall average, average attendance  → facts dict per student (1 decimal)
          │
   teacher selects a student
          ▼
 build_prompt  = prompts/system_prompt.txt + study_plan_prompt(.txt | _v2.txt)
                 + ONLY this student's facts as JSON (no CSV, no other names, no student id)
          ▼
 call_groq (JSON mode, temperature 0.3)  ◄──────────────┐ regenerate (max 3 attempts)
          │                                              │ with "Use only these figures: …"
          ▼                                              │
 parse JSON → validate_plan_schema → validate_numbers ───┘ on any failure
          │ all pass                    │ still failing after 3 attempts
          ▼                             ▼
 render_plan ✔ verified        render_plan with "⚠ unverified numbers" warning
          │
          ▼
 Download CSV / TXT
```

## Prompts

All prompts are plain files loaded by `app.py` (not hard-coded):

| File | Purpose |
|---|---|
| [`prompts/system_prompt.txt`](prompts/system_prompt.txt) | Role, "only use provided numbers", no negative labels, JSON-only output + schema |
| [`prompts/study_plan_prompt.txt`](prompts/study_plan_prompt.txt) | **v1** baseline: injects facts, areas to strengthen, 4 weeks, 2–4 tasks/week, progressive difficulty, week 4 = revision/mock test |
| [`prompts/study_plan_prompt_v2.txt`](prompts/study_plan_prompt_v2.txt) | **v2** = v1 plus ONE line: each task must name a syllabus topic and a time estimate |

Edge-case instructions (enrichment mode for students with no areas to strengthen; "do not guess marks" for
unavailable subjects) are short strings in `app.py` that are appended to the user prompt when needed.
Switch versions with the sidebar radio (or `PROMPT_VERSION=v2` in `.env`).

## Model

`llama-3.3-70b-versatile` on Groq (default). Override with `GROQ_MODEL` in `.env` or Streamlit secrets.

## Number-accuracy guard

After every reply the app extracts all numbers from the explanation and tasks and checks them against the allowed
set built from the facts (marks, totals, class averages, differences, attendance, overall average, plus rounded
and absolute variants such as `62.5 → 62 / 63` and `−5.3 → 5.3`). Always allowed: **Week 1–4** references and numbers
directly followed by a time/effort unit (minutes, hours, days, sessions, questions, papers). Anything else is
flagged with `st.warning`, then the model is re-prompted with "Use only these figures: …" (max 3 attempts). If it still
fails, the output is shown under a clear **unverified numbers** warning. The JSON schema (exactly 4 weeks, `week` 1–4,
non-empty `focus_subject`, non-empty string `tasks`) is validated the same way.

## Test results

Full details in [`test-log.md`](test-log.md).

| Layer | Result |
|---|---|
| Automated offline tests (`python tests/run_tests.py`): CSV validation, pandas maths, edge cases, schema validator, number guard, retry logic with a fake LLM | **24 / 24 passed** |
| UI smoke test (Streamlit AppTest, sample data, 4 students, missing-key path) | No exceptions |
| Real-LLM tests with Groq (v1) | ⟦PASTE SUMMARY after running, e.g. "11/12 verified first try"⟧ |

## Improvement and re-test (prompt v1 → v2)

- **Change:** one added requirement in v2 – every task names a syllabus topic and includes a time estimate.
- **Result:** ⟦PASTE from test-log.md §3, including before/after number-guard failure counts⟧
- **Verdict:** ⟦WRITE HONESTLY whether it helped⟧

Reproduce with `python tests/run_tests.py --live` (needs your API key; writes `tests/live_results.md`).

## Responsible AI checks

- **Numbers come from pandas, never the model.** The LLM only phrases the figures it is given and every number it
  writes is verified (see guard above); unverifiable output is visibly labelled.
- **Privacy / data minimisation.** Only the selected student's facts are sent: no CSV, no other students' names, and not
  even the student id. All sample data is synthetic.
- **No negative labels.** The system prompt bans "weak student / poor / lazy / failing"; the facts use the neutral keys
  `areas_to_strengthen` / `lowest_scoring_subject`. A regex scan of all generated plans is part of the test log.
- **No invented data.** Missing marks are excluded from every calculation and the model is told not to guess them.
  Students strong everywhere get an enrichment plan, not invented weaknesses.
- **Human in the loop.** The output is a draft for a teacher to review; the verification log is visible in the UI.
- **Known limit:** the guard checks that a number *exists* in the facts, not that it is attached to the right subject.
  Teachers should still sanity-check figures (see test-log §6).
- **Secrets.** API key only from `st.secrets` / environment; never in code or git.

## Run locally

```bash
git clone <your-repo-url> && cd student-insight-assistant
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # then put your real key in .env
streamlit run app.py
```

Get a free key at <https://console.groq.com/keys>. Tests: `python tests/run_tests.py` (offline, no key needed).
Regenerate the dataset: `python data/generate_data.py`.

Key lookup order: `st.secrets["GROQ_API_KEY"]` → environment / `.env`. Model: `GROQ_MODEL` (default
`llama-3.3-70b-versatile`).

## Deploy on Streamlit Community Cloud

1. Push the repo to GitHub (confirm `.env` is **not** committed: it is in `.gitignore`).
2. Go to <https://share.streamlit.io> → **Create app** → pick the repo, branch `main`, main file `4-ai-mini-project/app.py` (the path inside your portfolio repo).
3. Open **Advanced settings → Secrets** and paste:
   ```toml
   GROQ_API_KEY = "your real key"
   GROQ_MODEL = "llama-3.3-70b-versatile"
   ```
4. Deploy, open the app, click **Use sample data**, select a student and generate a plan.
5. Paste the live URL at the top of this README.

See also [`EVIDENCE.md`](EVIDENCE.md) (maps each T.I.M.E. requirement to its evidence) and [`sample-io/`](sample-io/).

## Project layout

```
app.py                      Streamlit app and all logic (functions listed below)
data/student_marks.csv      synthetic sample data
data/generate_data.py       seeded generator for the CSV
prompts/                    system prompt, v1 and v2 study-plan prompts
tests/run_tests.py          automated offline tests (+ --live LLM runner)
test-log.md                 test table, v1→v2 comparison, hand verification
```

Main functions in `app.py`: `load_and_validate`, `compute_facts`, `build_prompt`, `call_groq`,
`validate_numbers` (`allowed_number_set` + `find_unverified_numbers`), `validate_plan_schema`,
`generate_validated_plan` (retry loop), `render_plan`.

## Design notes

- The plan table is rendered as an HTML table (all text HTML-escaped) so each week's tasks appear as bullet lines;
  `st.dataframe` does not render line breaks inside cells.
- Average attendance is computed only over subjects with valid marks, to stay consistent with what the model sees.
- A student whose only gap is a missing subject has "no areas to strengthen", so they get the enrichment plan, and the
  prompt separately states which subject's marks are unavailable.
