# Mini-project evidence map (for the trainer)

| Guide requirement | Where it is |
|---|---|
| Problem (one line) | Below, and README.md → "Problem" |
| Solution / workflow / prompts | README.md → "AI workflow" and "Prompts"; files in `prompts/` |
| Working demo, real input → useful output | Run `streamlit run app.py`; live link in README.md; `sample-io/` |
| Testing, successes and failures counted | `test-log.md` §1 (24/24 offline tests; LLM results ⟦PASTE⟧) |
| Failure observations | `test-log.md` §6 plus ⟦PASTE any real failures you saw and why⟧ |
| One improvement + re-test (honest) | `test-log.md` §3 (prompt v1 → v2) |
| Responsible AI | README.md → "Responsible AI checks" |
| Implementation explanation | README.md → "Project layout" / "Design notes"; `app.py` docstrings |

**Problem statement (one line):** Teachers lack time to turn class marks into personal study guidance, so the app computes
each student's weak subjects with pandas and has an LLM draft a 4-week plan whose every number is verified against the data.

**Individual contribution:** ⟦WRITE in your own words what you built, changed and tested, and be ready to explain `app.py`.⟧
