# Scheme Finder India

A student project, not a government site. It helps students find government
scholarships: pick your home state on a map of India, see the central and state
schemes open to it, add a few optional details to rank them, and ask questions
answered from the official scheme PDFs with page references.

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
copy .env.example .env          # then put your Gemini key in .env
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
app/        server (FastAPI), CSV loading, matching, RAG, Gemini client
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
`closed` rows are shown in the app; `draft` rows never are. If one row is
invalid, the app refuses to load the file rather than loading part of it.

Run the tests with `pytest`.

## Status

Phases 0 (setup), 1 (data format and checks), 2 (map and scheme list) and 3
(personal matching) done. Running the app, adding a
scheme and adding a state will be documented here as later phases are built.
