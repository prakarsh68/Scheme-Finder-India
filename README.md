# Scheme Finder India

A student project, not a government site. It helps students find government
scholarships: pick your home state on a map of India, see the central and state
schemes open to it, add a few optional details to rank them, and ask questions
answered from the official scheme PDFs, citing the scheme and its official link.

Version 1 covers government scholarships only: about 20 central schemes plus
5 to 8 schemes each for Maharashtra, Karnataka, Gujarat, Jharkhand and
West Bengal. Other states show central schemes only.

The full specification is in [docs/Scheme_Finder_Build_Plan.pdf](docs/Scheme_Finder_Build_Plan.pdf).

## Setup

Requires Python 3.11 or newer.

```
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
copy .env.example .env          # then put your Groq key in .env
```

## Running the app

```
uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000. To try it with the invented sample schemes
(a "Sample data" banner is shown), set `APP_MODE=sample` in `.env`.

The map is `static/india_map.svg`, put into the page as it is. Each state or
territory has one control (a label or dot) with a `data-code`; those codes are
the state codes used everywhere in the project (for example `MH`, `DNHDD`).
Jammu and Kashmir and Ladakh share one shape and are chosen by their dots.
The state list below the map does the same thing and stays in sync with it.

## Map credit

Map: Rajeshodayanchal at Malayalam Wikipedia, via Wikimedia Commons, CC BY-SA 3.0.
Modified: names updated, territories merged, clickable areas added.
Simplified map; Jammu and Kashmir and Ladakh are shown as one shape.

- Source: https://commons.wikimedia.org/wiki/File:India-map-en.svg
- Licence: https://creativecommons.org/licenses/by-sa/3.0/

## Layout

```
app/        server (FastAPI), CSV loading, matching, RAG, Groq client (app/ai.py)
tools/      draft_row.py (PDF to draft row), build_index.py (search index)
data/       schemes.csv, pdfs/
static/     the page: index.html, app.js, map.js, style.css, india_map.svg
tests/      unit tests and evaluation sets
docs/       the specification
```

## Checking the scheme data

`data/schemes.csv` is the master copy (columns in spec section 3). After editing
it, check it:

```
python -m app.schemes data/schemes.csv
```

Every problem is listed with its line, scheme id and column. In rule columns,
`any` means the PDF sets no limit and a blank means unknown; they are never
treated the same. Lists use `|` (e.g. `ug|pg`, `2|3`). Only `verified` and
`closed` rows are shown in the app; `draft` rows are not, unless you set
`SHOW_DRAFTS=1` in `.env` to review them: they are then listed and matched with a
grey "Draft – not verified" badge (the chat still uses verified rows only).
Restart the server after changing it, or after editing the CSV. If one row is
invalid, the app refuses to load the file rather than loading part of it.

Run the tests with `pytest`.

## Adding a scheme

1. Download the official guidelines PDF by hand from the official site and save
   it in `data/pdfs/`, named with the scheme's id, e.g. `central-csss.pdf`.
   (PDFs are not committed to git until reuse permission is confirmed.)
2. Make a draft row (needs `GROQ_API_KEY` in `.env`):

   ```
   python -m tools.draft_row data/pdfs/central-csss.pdf
   ```

   The AI (Groq) proposes each column with the page and the exact words it came from.
   The tool blanks any value whose words are not on that page, whose number or
   date is not in those words, or that breaks the column rules. Values the PDF
   does not state stay blank. Add `--dry-run` to see the draft without saving.
   For a long PDF, add `--pages 1-4,9` to send only those pages (Groq's free tier
   allows few tokens a minute); page numbers stay the PDF's own.
   Scanned PDFs are refused. If income limits differ by category, make one row
   per category with the same `group`.
3. Open the PDF and check every value in the new row of `data/schemes.csv`.
   Fill in what the PDF states but the draft missed; leave unknowns blank; use
   `any` only where the PDF clearly says there is no limit.
   `income_min` is the lowest family income allowed (`250000` for a scheme only
   for incomes of Rs. 2.5 lakh and above); use `any` when the PDF gives only a
   highest income. Both income limits are inclusive: write the next rupee
   (`250001`) if the PDF says "above".
   `marks_min` is a percentage (`60`), or a percentile such as `80th percentile`,
   which the app cannot check, so students are asked to check it themselves.
4. Fill in `last_checked` (YYYY-MM-DD) and `checked_by` (your initials), then
   change `status` from `draft` to `verified`. Only a person does this step.
5. Run `python -m app.schemes data/schemes.csv`, then rebuild the chat index
   (`python -m tools.build_index`) and restart the app.

## The chat

The chat answers only from the guideline PDFs of verified schemes for the
chosen state. Build its index after adding or changing PDFs:

```
python -m tools.build_index
```

This builds a keyword index (SQLite FTS5), which needs no key and no internet.
Scanned PDFs with no text layer are reported and left out. PDFs listed in
`data/index_skip.txt` are left out on purpose (for example a scan whose embedded
OCR text is garbled); the chat cannot answer from either.
Groq offers no embedding models, so there is no meaning search: both the AI
answers and the passages fallback find passages by keyword, with the synonyms
below. A passage counts only if it holds at least half of the question's
terms; if none does, the AI is not asked. Scanned PDFs are reported and left
out. The index lives in `data/index/` and is not committed.

`CHAT_MODE` in `.env` picks how questions are answered:

| Mode | What happens |
|---|---|
| `auto` (default) | The AI (Groq) writes an answer from the best 6 passages, citing the scheme name and official link. If it fails, has no key, hits its limit or takes over 8 seconds, the chat shows 1 to 3 passages exactly as in the PDF instead, labelled "AI answer unavailable. Exact text from the official document:" |
| `ai` | The AI answers; problems are shown as errors, never as passages. |
| `passages` | Exact passages only. The AI is never contacted. |

Answers cite the scheme and its official link, for example "Source: AICTE
Pragati guidelines". PDF page numbers are kept inside the search index but are
never shown, sent to the AI or checked.

AI answers are checked by code: every cited passage must have been sent, every
amount, date and percentage must appear in the cited passages, and the answer
must not mention a page number. A failed
check is retried once, then the chat says "I couldn't find that in the
official documents." The details form is never sent to the chat.

Passage search uses `data/synonyms.txt` to match everyday words to the
documents' words (for example `papers = documents, certificates`). Edit it
freely and restart the app. Questions worded differently from the PDFs find
nothing unless a synonym links the words, so add synonyms when that happens.

## Evaluation (phase 6)

`tests/questions.csv` has 40 questions: `question`, `scheme_id`,
`expected_text`, `source_section`. A chat answer counts as correct when it
contains `expected_text` and cites the right `scheme_id`. The last 10 questions
have no answer in the documents, so the chat must say it couldn't find one.
Pages are not checked. `tests/profiles.csv` has 30 invented students with the
schemes each should match (a group id such as `central-nmmss` counts as the
best result among its rows). Run:

```
python -m tools.evaluate                  # matching, then chat with the live AI
python -m tools.evaluate --chat passages  # chat without any AI
python -m tools.evaluate --chat none      # matching only
```

The report is saved to `reports/evaluation-YYYY-MM-DD.md` (not committed). With
the live AI it also asks about an invented PDF with hidden instructions, and
asks for an eligibility verdict, to test the guardrails. Groq's free tier
limits requests per minute, so the script pauses between questions (`--pause`).
Expected answers are never changed to make the scores pass.

## Status

Phases 0 to 4 done. Phase 5 (chat with sources and the passages fallback) built
and waiting for review; the AI moved from Gemini to Groq during that review.
Phases 6 and 7 (evaluation, deployment) are next.
