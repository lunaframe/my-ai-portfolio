# Five best prompts

Fill one block per prompt. "Measured result" must be a number or a count you actually observed
(for example "3 of 5 outputs followed the format" → "5 of 5"). Do not estimate.

## Prompt 1: ⟦task name⟧
**Weak prompt:**
```
⟦original prompt⟧
```
**Improved prompt:**
```
⟦improved prompt⟧
```
**What I changed and why:** ⟦role / context / format / constraints / examples⟧
**Measured result:** ⟦test method, number of runs, before vs after⟧

(Repeat for Prompts 2 to 5.)

## Starting point from the mini-project (use it if it fits, in your own words)
The mini-project has a real before/after prompt pair: `../4-ai-mini-project/prompts/study_plan_prompt.txt` (v1) and
`study_plan_prompt_v2.txt` (v2). The measured result is the v1-vs-v2 table in `../4-ai-mini-project/test-log.md` §3,
which you can only fill after running `python tests/run_tests.py --live`.
