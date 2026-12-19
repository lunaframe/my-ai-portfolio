# Sample inputs and outputs

**Real input (from the sample CSV, computed by pandas)**
- `../data/student_marks.csv`: the class marks file uploaded in the app
- `facts_S003.json`: weak subjects (Maths, Physics), low attendance
- `facts_S001.json`: strong in every subject (enrichment plan expected)
- `facts_S007.json`: Physics marks missing (must not be guessed)
- `prompt_S003_v1_as_sent.txt`: the exact system + user messages sent to Groq for S003

**Real output: paste after running the app with your API key**
- `output_S003_v1.json` ⟦PASTE the raw JSON the model returned⟧
- `output_S003_v1_screenshot.png` ⟦PASTE screenshot of the plan table + "all numbers verified" banner⟧
- Same for S001 and S007 (and v2).
