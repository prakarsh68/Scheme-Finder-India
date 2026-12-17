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

## Layout

```
app/        server (FastAPI), CSV loading, matching, RAG, Gemini client
tools/      draft_row.py (PDF to draft row), build_index.py (search index)
data/       schemes.csv, pdfs/, india_states.geojson
static/     the page: index.html, app.js, map.js, style.css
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

Phases 0 (setup) and 1 (data format and checks) done. Running the app, adding a
scheme and adding a state will be documented here as later phases are built.
