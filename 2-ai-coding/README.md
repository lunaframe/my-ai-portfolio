# AI coding: a bug I found and fixed

> Draft based on a real bug that happened while building the mini-project. Re-write the explanation in your own words
> and confirm every detail matches what you saw. If you prefer a different bug, replace this one.

## Code written by AI
`marks_table()` in `../4-ai-mini-project/app.py`. It builds the per-student marks table and shows missing marks as
"not available". The first AI-written version:

```python
return table.apply(lambda col: col.map(
    lambda v: "not available" if pd.isna(v) else f"{v:g}"))
```

## The bug
Selecting a student made the app crash with `ValueError: Unknown format code 'g' for object of type 'str'`.
(An earlier version without this formatting gave an Arrow warning: numbers and the text "not available" in one column.)

## How I found it
I ran the Streamlit app under Streamlit's `AppTest` harness, selected a student, and read `at.exception`. The traceback
pointed at the lambda in `marks_table`. The `Subject` column holds text, and `apply` ran the number format on every column.

## The fix
Format only the numeric columns:

```python
for col in table.columns[1:]:
    table[col] = table[col].map(lambda v: "not available" if pd.isna(v) else f"{v:g}")
return table
```

## Verified
Re-ran `AppTest` for students S007 (missing marks), S001 and S003: no exceptions, and the S007 table shows
"not available" for Physics. ⟦add anything else you checked⟧

## Other AI-code issues caught while building (optional extras)
- A test of mine claimed the number guard flagged "Question 7", but 7 happened to be an allowed figure, so the guard
  was right and my test was wrong. I changed the test to use numbers that are provably not in the facts.
- `use_container_width` is deprecated in current Streamlit; replaced with `width="stretch"` and raised the minimum
  Streamlit version.
