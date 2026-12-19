"""Student Performance Insight Assistant (T.I.M.E. Generative AI mini-project AI-01).

A teacher uploads a class marks CSV. Pandas computes every figure (totals,
class averages, weak subjects, attendance). The Groq LLM only *writes* an
explanation and a 4-week study plan, and every number it writes is checked
against the pandas-computed facts (the "number-accuracy guard").

Run:  streamlit run app.py
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import altair as alt
import groq
import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from groq import Groq

logging.getLogger("streamlit").setLevel(logging.ERROR)

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #
BASE_DIR = Path(__file__).parent
PROMPT_DIR = BASE_DIR / "prompts"
SAMPLE_CSV = BASE_DIR / "data" / "student_marks.csv"

REQUIRED_COLUMNS = ["student_id", "name", "subject", "internal_marks", "external_marks", "attendance_pct"]
RANGES = {"internal_marks": (0, 40), "external_marks": (0, 60), "attendance_pct": (0, 100)}

PASS_MARK = 50            # total below this -> area to strengthen
GAP_THRESHOLD = 10.0      # more than this many marks below class average -> area to strengthen
MAX_ATTEMPTS = 3          # LLM attempts (first try + regenerations)
DEFAULT_MODEL = "llama-3.3-70b-versatile"
PROMPT_FILES = {"v1": "study_plan_prompt.txt", "v2": "study_plan_prompt_v2.txt"}

REMEDIATION_TEXT = (
    "Prioritise the areas to strengthen, starting with the lowest-scoring subject. "
    "Keep light maintenance tasks for the other subjects where helpful."
)
ENRICHMENT_TEXT = (
    "This student has NO areas to strengthen. Do NOT invent weaknesses and do NOT write remedial tasks. "
    "Focus on enrichment (extension problems, small projects), revision, and maintaining consistency "
    "across all subjects."
)
UNAVAILABLE_TEXT = (
    "Marks are not available for: {subjects}. Do not guess, estimate or invent marks for these subjects, "
    "and do not use them as a focus subject."
)


class DataValidationError(ValueError):
    """Raised when the uploaded CSV fails validation (message is user-facing)."""


class LLMError(RuntimeError):
    """Raised for Groq / configuration problems (message is user-facing)."""


# --------------------------------------------------------------------------- #
# Settings & secrets
# --------------------------------------------------------------------------- #
def _from_secrets(name: str) -> Optional[str]:
    """Read a value from st.secrets, returning None if secrets are not configured."""
    try:
        value = st.secrets[name]
    except Exception:  # no secrets file, missing key, or not running under Streamlit
        return None
    value = str(value).strip()
    return value or None


def get_setting(name: str, default: Optional[str] = None) -> Optional[str]:
    """Return a setting from st.secrets first, then environment / .env, else default."""
    value = _from_secrets(name)
    if value:
        return value
    load_dotenv()
    value = (os.getenv(name) or "").strip()
    return value or default


def get_api_key() -> Optional[str]:
    """Return the Groq API key, or None if missing / still the .env.example placeholder."""
    key = get_setting("GROQ_API_KEY")
    if not key or key == "your_key_here":
        return None
    return key


def get_model() -> str:
    """Return the Groq model name (GROQ_MODEL, default llama-3.3-70b-versatile)."""
    return get_setting("GROQ_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL


# --------------------------------------------------------------------------- #
# 1. CSV loading and validation
# --------------------------------------------------------------------------- #
def _describe_rows(df: pd.DataFrame, mask: pd.Series, column: Optional[str] = None, limit: int = 5) -> str:
    """Describe up to `limit` offending rows as 'row N (S001, Maths): value'."""
    parts = []
    for idx in df.index[mask][:limit]:
        who = f"{df.at[idx, 'student_id']}, {df.at[idx, 'subject']}"
        val = f": {df.at[idx, column]}" if column else ""
        parts.append(f"row {idx + 2} ({who}){val}")
    extra = int(mask.sum()) - limit
    return "; ".join(parts) + (f"; and {extra} more" if extra > 0 else "")


@st.cache_data(show_spinner=False)
def load_and_validate(file_bytes: bytes) -> pd.DataFrame:
    """Parse and validate the marks CSV.

    Blank marks / attendance cells are allowed (treated as missing). Anything
    else that is non-numeric or out of range raises DataValidationError with a
    teacher-friendly message.
    """
    if not file_bytes or not file_bytes.strip():
        raise DataValidationError("The file is empty. Please upload a CSV that contains the marks data.")
    try:
        raw = pd.read_csv(io.BytesIO(file_bytes), dtype=str, encoding="utf-8-sig")
    except pd.errors.EmptyDataError:
        raise DataValidationError("The file is empty. Please upload a CSV that contains the marks data.")
    except UnicodeDecodeError:
        raise DataValidationError("The file could not be read as text. Please save it as a UTF-8 CSV.")
    except pd.errors.ParserError:
        raise DataValidationError("The file is not a valid CSV (rows have inconsistent columns).")

    raw.columns = [str(c).strip().lower() for c in raw.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in raw.columns]
    if missing:
        raise DataValidationError(
            f"Missing required column(s): {', '.join(missing)}. "
            f"Required columns are: {', '.join(REQUIRED_COLUMNS)}. "
            f"Columns found: {', '.join(raw.columns) or 'none'}."
        )
    df = raw[REQUIRED_COLUMNS].dropna(how="all").reset_index(drop=True)
    if df.empty:
        raise DataValidationError("The file has a header row but no data rows.")

    for col in ("student_id", "name", "subject"):
        df[col] = df[col].astype("string").str.strip()
        blank = df[col].isna() | (df[col] == "")
        if blank.any():
            raise DataValidationError(f"Column '{col}' has blank values ({_describe_rows(df.fillna(''), blank)}).")
        df[col] = df[col].astype(str)

    for col, (lo, hi) in RANGES.items():
        numeric = pd.to_numeric(df[col], errors="coerce")
        non_numeric = df[col].notna() & numeric.isna()
        if non_numeric.any():
            raise DataValidationError(
                f"Column '{col}' must be numeric. Non-numeric values found: {_describe_rows(df, non_numeric, col)}."
            )
        out_of_range = numeric.notna() & ((numeric < lo) | (numeric > hi))
        if out_of_range.any():
            raise DataValidationError(
                f"Column '{col}' must be between {lo} and {hi}. Out-of-range values: "
                f"{_describe_rows(df, out_of_range, col)}."
            )
        df[col] = numeric

    dupes = df.duplicated(["student_id", "subject"], keep=False)
    if dupes.any():
        raise DataValidationError(f"Duplicate student/subject rows found: {_describe_rows(df, dupes)}.")
    return df


# --------------------------------------------------------------------------- #
# 2. Pandas computations -> facts
# --------------------------------------------------------------------------- #
def _r1(value: Any) -> Optional[float]:
    """Round to 1 decimal; NaN/None -> None."""
    return None if value is None or pd.isna(value) else round(float(value), 1)


def _student_facts(sdf: pd.DataFrame, class_avg: pd.Series) -> dict[str, Any]:
    """Build the facts dict for one student (this is exactly what the LLM sees).

    Subjects whose internal or external marks are missing are excluded from every
    calculation (including average attendance) and listed in marks_not_available.
    """
    valid = sdf[sdf["total_marks"].notna()]
    unavailable = sdf.loc[sdf["total_marks"].isna(), "subject"].tolist()
    subjects: list[dict[str, Any]] = []
    for _, row in valid.iterrows():
        avg = class_avg[row["subject"]]
        diff = row["total_marks"] - avg
        weak = row["total_marks"] < PASS_MARK or diff < -GAP_THRESHOLD
        subjects.append({
            "subject": row["subject"],
            "internal_marks": _r1(row["internal_marks"]),
            "external_marks": _r1(row["external_marks"]),
            "total_marks": _r1(row["total_marks"]),
            "class_average": _r1(avg),
            "difference_from_class_average": _r1(diff),
            "attendance_pct": _r1(row["attendance_pct"]),
            "status": "area_to_strengthen" if weak else "on_track",
        })
    weak_subjects = [s["subject"] for s in subjects if s["status"] == "area_to_strengthen"]
    lowest = min(subjects, key=lambda s: s["total_marks"])["subject"] if subjects else None
    return {
        "student_name": str(sdf["name"].iloc[0]),
        "has_valid_marks": bool(subjects),
        "overall_average": _r1(valid["total_marks"].mean()) if subjects else None,
        "average_attendance_pct": _r1(valid["attendance_pct"].mean()) if subjects else None,
        "subjects": subjects,
        "lowest_scoring_subject": lowest,
        "areas_to_strengthen": weak_subjects,
        "no_areas_to_strengthen": bool(subjects) and not weak_subjects,
        "marks_not_available": unavailable,
        "grading_rules": {"max_internal_marks": 40, "max_external_marks": 60,
                          "max_total_marks": 100, "pass_mark": PASS_MARK,
                          "flag_gap_below_class_average": int(GAP_THRESHOLD)},
    }


@st.cache_data(show_spinner=False)
def compute_facts(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, float], dict[str, dict[str, Any]]]:
    """Compute totals, class averages and a facts dict per student (keyed by student_id).

    Returns (df with total_marks, class average per subject, facts by student_id).
    total_marks is NaN when either component is missing; NaNs are ignored in averages.
    """
    data = df.copy()
    data["total_marks"] = data["internal_marks"] + data["external_marks"]
    class_avg = data.groupby("subject", sort=False)["total_marks"].mean()
    facts = {sid: _student_facts(sdf, class_avg) for sid, sdf in data.groupby("student_id", sort=False)}
    return data, class_avg.to_dict(), facts


# --------------------------------------------------------------------------- #
# 3. Prompt building
# --------------------------------------------------------------------------- #
def load_prompt(filename: str) -> str:
    """Load a prompt template from the prompts/ folder."""
    return (PROMPT_DIR / filename).read_text(encoding="utf-8").strip()


def build_prompt(facts: dict[str, Any], version: str = "v1") -> list[dict[str, str]]:
    """Build the chat messages (system + user) for one student's facts and a prompt version."""
    if version not in PROMPT_FILES:
        raise ValueError(f"Unknown prompt version: {version}")
    if facts["no_areas_to_strengthen"]:
        mode = ENRICHMENT_TEXT
    else:
        mode = REMEDIATION_TEXT
    if facts["marks_not_available"]:
        mode += "\n" + UNAVAILABLE_TEXT.format(subjects=", ".join(facts["marks_not_available"]))
    user = (
        load_prompt(PROMPT_FILES[version])
        .replace("{facts_json}", json.dumps(facts, indent=2, allow_nan=False))
        .replace("{areas_to_strengthen}", ", ".join(facts["areas_to_strengthen"]) or "none")
        .replace("{marks_not_available}", ", ".join(facts["marks_not_available"]) or "none")
        .replace("{mode_instructions}", mode)
    )
    return [{"role": "system", "content": load_prompt("system_prompt.txt")},
            {"role": "user", "content": user}]


# --------------------------------------------------------------------------- #
# 4. Groq call
# --------------------------------------------------------------------------- #
def call_groq(client: Groq, model: str, messages: list[dict[str, str]]) -> str:
    """Call Groq in JSON mode (temperature 0.3) and return the raw text.

    All API problems are converted to LLMError with a clear, non-technical message.
    """
    try:
        response = client.chat.completions.create(
            model=model, messages=messages, temperature=0.3,
            response_format={"type": "json_object"},
        )
    except groq.AuthenticationError:
        raise LLMError("Groq rejected the API key. Please check GROQ_API_KEY.")
    except groq.RateLimitError:
        raise LLMError("Groq rate limit reached. Please wait a minute and try again.")
    except groq.APITimeoutError:
        raise LLMError("The request to Groq timed out. Please try again.")
    except groq.APIConnectionError:
        raise LLMError("Could not reach the Groq API. Check your internet connection and try again.")
    except groq.BadRequestError:
        raise LLMError("Groq could not process the request. Check that GROQ_MODEL is a valid model name.")
    except groq.APIStatusError as exc:
        raise LLMError(f"Groq returned an error (HTTP {exc.status_code}). Please try again shortly.")
    content = response.choices[0].message.content if response.choices else None
    if not content or not content.strip():
        raise LLMError("Groq returned an empty response. Please try again.")
    return content


def make_groq_caller(api_key: str, model: str) -> Callable[[list[dict[str, str]]], str]:
    """Return a function messages -> raw LLM text, bound to a Groq client."""
    client = Groq(api_key=api_key, timeout=30.0, max_retries=1)
    return lambda messages: call_groq(client, model, messages)


# --------------------------------------------------------------------------- #
# 5. Validation: JSON schema + number-accuracy guard
# --------------------------------------------------------------------------- #
def parse_llm_json(text: str) -> dict[str, Any]:
    """Parse the LLM reply as JSON; raise ValueError if it is not valid JSON."""
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError as exc:
        raise ValueError(f"Reply was not valid JSON ({exc.msg}).")


def validate_plan_schema(data: Any) -> list[str]:
    """Return a list of schema problems (empty list = valid).

    Rules: object with non-empty 'explanation'; 'plan' has exactly 4 items for
    weeks 1..4; focus_subject non-empty string; tasks non-empty list of strings.
    """
    if not isinstance(data, dict):
        return ["Top-level JSON must be an object."]
    errors: list[str] = []
    if not isinstance(data.get("explanation"), str) or not data["explanation"].strip():
        errors.append("'explanation' must be a non-empty string.")
    plan = data.get("plan")
    if not isinstance(plan, list):
        return errors + ["'plan' must be a list."]
    if len(plan) != 4:
        errors.append(f"'plan' must contain exactly 4 weeks (got {len(plan)}).")
    for pos, item in enumerate(plan, start=1):
        if not isinstance(item, dict):
            errors.append(f"plan[{pos}] must be an object.")
            continue
        week = item.get("week")
        if isinstance(week, bool) or not isinstance(week, int) or week != pos:
            errors.append(f"plan[{pos}]: 'week' must be the number {pos}.")
        if not isinstance(item.get("focus_subject"), str) or not item["focus_subject"].strip():
            errors.append(f"plan[{pos}]: 'focus_subject' must be a non-empty string.")
        tasks = item.get("tasks")
        if (not isinstance(tasks, list) or not tasks
                or not all(isinstance(t, str) and t.strip() for t in tasks)):
            errors.append(f"plan[{pos}]: 'tasks' must be a non-empty list of non-empty strings.")
    return errors


_UNIT = r"(?:min(?:ute)?s?|hours?|hrs?|days?|sessions?|questions?|papers?|weeks?)"
_WEEK_REF = re.compile(r"\bweeks?\s*[1-4](?:\s*(?:-|–|to|and|&)\s*[1-4])?\b", re.I)
_UNIT_NUMBER = re.compile(
    rf"(?<![\w.])\d+(?:\.\d+)?(?:\s*(?:-|–|to)\s*\d+(?:\.\d+)?)?\s*-?\s*{_UNIT}\b", re.I)
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")


def _round_half_up(value: float, digits: int) -> float:
    factor = 10 ** digits
    return math.copysign(math.floor(abs(value) * factor + 0.5) / factor, value)


def collect_numbers(obj: Any) -> list[float]:
    """Recursively collect every numeric value (not bool/NaN) inside a facts structure."""
    if isinstance(obj, bool):
        return []
    if isinstance(obj, (int, float)):
        return [] if (isinstance(obj, float) and math.isnan(obj)) else [float(obj)]
    if isinstance(obj, dict):
        return [n for v in obj.values() for n in collect_numbers(v)]
    if isinstance(obj, (list, tuple)):
        return [n for v in obj for n in collect_numbers(v)]
    return []


def allowed_number_set(facts: dict[str, Any]) -> set[float]:
    """All figures the LLM may quote: every fact value plus rounded / absolute variants.

    e.g. 62.5 also allows 62.5, 63 (half-up), 62 (Python round), and |value| for
    signed differences (-5.3 -> 5.3).
    """
    allowed: set[float] = set()
    for value in collect_numbers(facts):
        for variant in (value, abs(value), round(value), round(abs(value)),
                        _round_half_up(abs(value), 0), _round_half_up(abs(value), 1)):
            allowed.add(round(float(variant), 6))
    return allowed


def format_allowed_figures(facts: dict[str, Any]) -> str:
    """Human-readable list of the facts' figures, used in the regeneration instruction."""
    values = sorted({round(abs(v), 6) for v in collect_numbers(facts)})
    return ", ".join(f"{v:g}" for v in values)


def find_unverified_numbers(text: str, allowed: set[float]) -> list[str]:
    """Return numbers in `text` that are neither allowed figures nor whitelisted.

    Whitelisted: week references (Week 1-4) and numbers directly followed by a
    time/effort unit (minutes, hours, days, sessions, questions, papers, weeks).
    """
    cleaned = _WEEK_REF.sub(" ", text)
    cleaned = _UNIT_NUMBER.sub(" ", cleaned)
    offenders: list[str] = []
    for token in _NUMBER.findall(cleaned):
        if round(float(token), 6) not in allowed and token not in offenders:
            offenders.append(token)
    return offenders


def validate_numbers(text: str, facts: dict[str, Any]) -> list[str]:
    """Number-accuracy guard: return the numbers in `text` that are not backed by `facts`."""
    return find_unverified_numbers(text, allowed_number_set(facts))


def plan_text(data: dict[str, Any]) -> str:
    """All free text of a plan (explanation + tasks) that the number guard inspects."""
    parts = [data["explanation"]]
    for item in data["plan"]:
        parts.extend(item["tasks"])
    return "\n".join(parts)


@dataclass
class AttemptRecord:
    """Outcome of one LLM attempt."""
    attempt: int
    status: str = ""                      # ok | invalid_json | schema_error | unverified_numbers
    details: list[str] = field(default_factory=list)
    offending_numbers: list[str] = field(default_factory=list)


@dataclass
class PlanResult:
    """Final outcome of generate_validated_plan."""
    explanation: str = ""
    plan: list[dict[str, Any]] = field(default_factory=list)
    verified: bool = False
    error: Optional[str] = None
    attempts: list[AttemptRecord] = field(default_factory=list)


def generate_validated_plan(
    facts: dict[str, Any],
    version: str,
    llm_call: Callable[[list[dict[str, str]]], str],
    max_attempts: int = MAX_ATTEMPTS,
    on_attempt: Optional[Callable[[AttemptRecord, bool], None]] = None,
) -> PlanResult:
    """Generate a plan and verify JSON, schema and numbers; regenerate up to `max_attempts` times.

    `llm_call` maps chat messages to raw reply text (injectable for testing).
    `on_attempt(record, will_retry)` is called after every failed attempt so the UI can warn.
    If numbers stay unverified after the last attempt, the last schema-valid output is
    returned with verified=False. If no schema-valid output was ever produced, `error` is set.
    LLMError (API problems) propagates to the caller.
    """
    messages = build_prompt(facts, version)
    allowed = allowed_number_set(facts)
    figures = format_allowed_figures(facts)
    result = PlanResult()
    last_valid: Optional[dict[str, Any]] = None

    for n in range(1, max_attempts + 1):
        raw = llm_call(messages)
        rec = AttemptRecord(attempt=n)
        try:
            data = parse_llm_json(raw)
        except ValueError as exc:
            rec.status, rec.details = "invalid_json", [str(exc)]
            correction = "Your previous reply was not valid JSON. Return ONLY a valid JSON object in the exact schema."
        else:
            problems = validate_plan_schema(data)
            if problems:
                rec.status, rec.details = "schema_error", problems
                correction = ("Your previous reply did not match the schema: " + " ".join(problems)
                              + " Return the corrected JSON object only.")
            else:
                bad = find_unverified_numbers(plan_text(data), allowed)
                if not bad:
                    rec.status = "ok"
                    result.attempts.append(rec)
                    result.explanation, result.plan, result.verified = data["explanation"], data["plan"], True
                    return result
                last_valid = data
                rec.status, rec.offending_numbers = "unverified_numbers", bad
                correction = (f"Your previous reply contained numbers that are not in the facts: {', '.join(bad)}. "
                              f"Use only these figures: {figures}. Remove or reword anything else, "
                              "and return the full corrected JSON object only.")
        result.attempts.append(rec)
        if on_attempt:
            on_attempt(rec, n < max_attempts)
        messages = messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": correction}]

    if last_valid is not None:
        result.explanation, result.plan, result.verified = last_valid["explanation"], last_valid["plan"], False
    else:
        result.error = ("The AI did not return a valid study plan after "
                        f"{max_attempts} attempts. Please try again.")
    return result


# --------------------------------------------------------------------------- #
# 6. Rendering and downloads
# --------------------------------------------------------------------------- #
def plan_to_csv(plan: list[dict[str, Any]]) -> str:
    """Plan as CSV text with columns week, focus_subject, tasks (tasks separated by ' | ')."""
    frame = pd.DataFrame({
        "week": [p["week"] for p in plan],
        "focus_subject": [p["focus_subject"] for p in plan],
        "tasks": [" | ".join(p["tasks"]) for p in plan],
    })
    return frame.to_csv(index=False)


def plan_to_txt(student_name: str, result: PlanResult) -> str:
    """Plain-text export of the explanation and plan."""
    lines = [f"Study plan for {student_name}", ""]
    if not result.verified:
        lines += ["WARNING: some numbers in this output could not be verified against the marks data.", ""]
    lines += ["Why this plan:", result.explanation, "", "4-week plan:"]
    for p in result.plan:
        lines.append(f"Week {p['week']} - {p['focus_subject']}")
        lines += [f"  - {t}" for t in p["tasks"]]
    return "\n".join(lines) + "\n"


def plan_table_html(plan: list[dict[str, Any]]) -> str:
    """HTML table of the plan with tasks as bullet lines (all text HTML-escaped)."""
    cell = "padding:8px 10px;border:1px solid rgba(128,128,128,.35);vertical-align:top;text-align:left;"
    rows = "".join(
        f"<tr><td style='{cell}'>{p['week']}</td><td style='{cell}'>{html.escape(p['focus_subject'])}</td>"
        f"<td style='{cell}'>{'<br>'.join('• ' + html.escape(t) for t in p['tasks'])}</td></tr>"
        for p in plan
    )
    head = "".join(f"<th style='{cell}'>{h}</th>" for h in ("Week", "Focus subject", "Tasks"))
    return f"<table style='width:100%;border-collapse:collapse'><tr>{head}</tr>{rows}</table>"


def render_plan(result: PlanResult, student_name: str, key: str) -> None:
    """Show explanation, plan table, verification status and download buttons."""
    if result.error:
        st.error(result.error)
        return
    if result.verified:
        st.success("All numbers in this explanation and plan were checked against the marks data.")
    else:
        st.warning("⚠️ Unverified numbers: this output still contains figures that could not be matched "
                   "to the marks data after "
                   f"{len(result.attempts)} attempts. Please check the figures before using it.")
    st.markdown("#### Why this plan?")
    st.write(result.explanation)
    st.markdown("#### 4-week study plan")
    st.markdown(plan_table_html(result.plan), unsafe_allow_html=True)
    col1, col2 = st.columns(2)
    col1.download_button("⬇️ Download plan (CSV)", plan_to_csv(result.plan), f"study_plan_{key}.csv",
                         "text/csv", key=f"csv_{key}")
    col2.download_button("⬇️ Download plan + explanation (TXT)", plan_to_txt(student_name, result),
                         f"study_plan_{key}.txt", "text/plain", key=f"txt_{key}")
    with st.expander("Verification log"):
        for rec in result.attempts:
            extra = ""
            if rec.offending_numbers:
                extra = f" - unverified numbers: {', '.join(rec.offending_numbers)}"
            elif rec.details:
                extra = " - " + " ".join(rec.details)
            st.write(f"Attempt {rec.attempt}: {rec.status}{extra}")


def marks_table(facts_df: pd.DataFrame, class_avg: dict[str, float], student_id: str) -> pd.DataFrame:
    """Per-subject table for one student (missing marks shown as 'not available')."""
    sdf = facts_df[facts_df["student_id"] == student_id]
    table = pd.DataFrame({
        "Subject": sdf["subject"].values,
        "Internal (/40)": sdf["internal_marks"].values,
        "External (/60)": sdf["external_marks"].values,
        "Total (/100)": sdf["total_marks"].values,
        "Class average": [round(class_avg[s], 1) if pd.notna(class_avg[s]) else None for s in sdf["subject"]],
        "Attendance %": sdf["attendance_pct"].values,
    })
    # Strings keep the column types uniform for display (numbers and "not available" mixed would break Arrow).
    for col in table.columns[1:]:
        table[col] = table[col].map(lambda v: "not available" if pd.isna(v) else f"{v:g}")
    return table



def marks_chart(facts: dict[str, Any]) -> Optional[alt.Chart]:
    """Grouped bar chart: student's total vs class average per subject (None if no data)."""
    if not facts["subjects"]:
        return None
    long = pd.DataFrame([
        {"Subject": s["subject"], "Series": label, "Marks": s[key]}
        for s in facts["subjects"]
        for label, key in (("Student total", "total_marks"), ("Class average", "class_average"))
    ])
    return (alt.Chart(long).mark_bar()
            .encode(x=alt.X("Subject:N", title=None), xOffset="Series:N",
                    y=alt.Y("Marks:Q", scale=alt.Scale(domain=[0, 100]), title="Marks (out of 100)"),
                    color=alt.Color("Series:N", title=None), tooltip=["Subject", "Series", "Marks"])
            .properties(height=320))


# --------------------------------------------------------------------------- #
# Streamlit UI
# --------------------------------------------------------------------------- #
def main() -> None:
    """Streamlit entry point."""
    st.set_page_config(page_title="Student Performance Insight Assistant", page_icon="📊", layout="wide")
    st.title("📊 Student Performance Insight Assistant")
    st.caption("Upload class marks → pandas finds the areas to strengthen → AI drafts a 4-week plan. "
               "Every figure comes from pandas; the AI's numbers are verified.")

    with st.sidebar:
        st.header("Settings")
        version = st.radio("Prompt version", list(PROMPT_FILES),
                           index=0 if (get_setting("PROMPT_VERSION", "v1") == "v1") else 1,
                           help="v1 = baseline prompt, v2 = adds topic + time estimate per task.")
        st.write(f"Model: `{get_model()}`")
        st.write("API key: " + ("✅ found" if get_api_key() else "❌ not set"))

    # ---- 1. Upload / sample data
    uploaded = st.file_uploader("Upload class marks CSV", type=["csv"])
    if st.button("Use sample data"):
        st.session_state["use_sample"] = True
    file_bytes: Optional[bytes] = None
    if uploaded is not None:
        file_bytes = uploaded.getvalue()
        source = f"uploaded file: {uploaded.name}"
    elif st.session_state.get("use_sample"):
        file_bytes = SAMPLE_CSV.read_bytes()
        source = "sample dataset (synthetic)"
    if file_bytes is None:
        st.info("Upload a CSV with columns: " + ", ".join(REQUIRED_COLUMNS) + " - or click **Use sample data**.")
        st.stop()
    try:
        df = load_and_validate(file_bytes)
    except DataValidationError as exc:
        st.error(f"❌ {exc}")
        st.stop()

    st.success(f"Loaded {len(df)} rows for {df['student_id'].nunique()} students from the {source}.")
    with st.expander("Preview data", expanded=False):
        st.dataframe(df, width="stretch")

    data, class_avg, facts_by_student = compute_facts(df)

    # ---- 2. Class overview
    st.subheader("Class overview")
    overview = (data.groupby("subject", sort=False)["total_marks"].mean().round(1)
                .rename("Class average (/100)").reset_index().rename(columns={"subject": "Subject"}))
    st.dataframe(overview, hide_index=True, width="stretch")

    # ---- 3. Student selection
    st.subheader("Student")
    labels = {sid: f"{sid} - {f['student_name']}" for sid, f in facts_by_student.items()}
    student_id = st.selectbox("Select a student", list(labels), format_func=labels.get)
    facts = facts_by_student[student_id]

    if not facts["has_valid_marks"]:
        st.error("This student has no valid marks (internal and external marks are missing for every subject), "
                 "so no analysis or study plan can be generated.")
        st.dataframe(marks_table(data, class_avg, student_id), hide_index=True, width="stretch")
        st.stop()

    c1, c2, c3 = st.columns(3)
    c1.metric("Overall average", f"{facts['overall_average']}")
    c2.metric("Average attendance", f"{facts['average_attendance_pct']}%")
    c3.metric("Lowest-scoring subject", facts["lowest_scoring_subject"])
    st.dataframe(marks_table(data, class_avg, student_id), hide_index=True, width="stretch")
    if facts["marks_not_available"]:
        st.info(f"ℹ️ Marks not available for: {', '.join(facts['marks_not_available'])}. "
                "These subjects are excluded from all calculations, and the AI is told not to guess them.")
    if facts["no_areas_to_strengthen"]:
        st.success("No areas to strengthen: the plan will focus on enrichment, revision and consistency.")
    else:
        st.write("**Areas to strengthen:** " + ", ".join(facts["areas_to_strengthen"]))
    chart = marks_chart(facts)
    if chart is not None:
        st.altair_chart(chart, width="stretch")

    # ---- 4. AI study plan
    st.subheader("AI study plan")
    result_key = hashlib.md5(json.dumps([student_id, version, facts], sort_keys=True).encode()).hexdigest()[:12]
    results = st.session_state.setdefault("plan_results", {})
    if st.button("Generate study plan", type="primary"):
        api_key = get_api_key()
        if not api_key:
            st.error("🔑 No Groq API key found. Add GROQ_API_KEY to a .env file (see .env.example) or to "
                     "Streamlit secrets, then restart the app.")
        else:
            warn_box = st.container()

            def show_attempt(rec: AttemptRecord, will_retry: bool) -> None:
                suffix = " Regenerating with stricter instructions…" if will_retry else ""
                if rec.status == "unverified_numbers":
                    warn_box.warning(f"Attempt {rec.attempt}: numbers not found in the marks data: "
                                     f"{', '.join(rec.offending_numbers)}.{suffix}")
                elif rec.status == "invalid_json":
                    warn_box.warning(f"Attempt {rec.attempt}: the AI reply was not valid JSON.{suffix}")
                else:
                    warn_box.warning(f"Attempt {rec.attempt}: the AI reply had the wrong structure.{suffix}")

            try:
                with st.spinner("Generating and verifying the plan…"):
                    results[result_key] = generate_validated_plan(
                        facts, version, make_groq_caller(api_key, get_model()), on_attempt=show_attempt)
            except LLMError as exc:
                st.error(f"❌ {exc}")
            except Exception:  # never show a stack trace to the teacher
                st.error("❌ Something unexpected went wrong while generating the plan. Please try again.")
    if result_key in results:
        render_plan(results[result_key], facts["student_name"], result_key)


if __name__ == "__main__":
    main()
