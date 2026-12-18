"""Build the chat's search index from the official PDFs.

    python -m tools.build_index

Every PDF named in the pdf_file column of data/schemes.csv is read from
data/pdfs/, split into passages and stored in SQLite FTS5 in data/index/
(keyword search). No key and no internet are needed. Drafts are indexed too, so a scheme can be searched as soon as it is verified; the chat
only ever searches verified schemes. Scanned or unreadable PDFs are reported
and left out, never indexed as empty text.

PDFs listed in data/index_skip.txt are left out on purpose, for example a scan whose
embedded OCR text is not official text. One file name per line; text after # is the reason.

The index is rebuilt from scratch each time. Run it again after adding a PDF.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.rag import INDEX_DIR, PDF_DIR, Index
from app.schemes import SchemeDataError, validate_file

ROOT = Path(__file__).resolve().parent.parent
CSV = ROOT / "data" / "schemes.csv"
SKIP_LIST = ROOT / "data" / "index_skip.txt"


def pdfs_in_csv(csv_path: Path, pdf_dir: Path) -> list[tuple[str, Path]]:
    schemes, issues = validate_file(csv_path)
    if issues:
        raise SchemeDataError(csv_path, issues)
    names = dict.fromkeys(s.pdf_file for s in schemes if s.pdf_file)
    return [(name, pdf_dir / name) for name in names]


def read_skip_list(path: Path) -> dict[str, str]:
    """{file name: reason} from a skip list; a missing file means nothing is skipped."""
    if not path.exists():
        return {}
    skip = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        name, _, reason = line.partition("#")
        if name.strip():
            skip[name.strip()] = reason.strip()
    return skip


def build(csv_path: Path, pdf_dir: Path, index_dir: Path, skip: dict[str, str] | None = None) -> list[dict]:
    pdfs = pdfs_in_csv(csv_path, pdf_dir)
    skipped = [(name, (skip or {})[name]) for name, _ in pdfs if name in (skip or {})]
    pdfs = [(name, path) for name, path in pdfs if name not in (skip or {})]
    print(f"Indexing {len(pdfs)} PDF(s) named in {csv_path.name}:")
    report = Index(index_dir).build(pdfs)
    for name, reason in skipped:
        print(f"  SKIPPED  {name}: listed in the skip list" + (f" ({reason})" if reason else ""))

    named = {name for name, _ in pdfs} | {name for name, _ in skipped}
    extra = sorted(p.name for p in pdf_dir.glob("*.pdf") if p.name not in named)
    if extra:
        print(f"Not indexed, because no row in {csv_path.name} names them: {', '.join(extra)}")
    problems = [r for r in report if r["status"] != "indexed"]
    total = sum(r["passages"] for r in report)
    print(f"Done: {total} passages from {len(report) - len(problems)} PDF(s) in {index_dir}.")
    if problems:
        print(f"{len(problems)} PDF(s) could not be indexed; the chat will say so for those schemes.")
    flagged = [r for r in report if r.get("warning")]
    if flagged:
        print(f"{len(flagged)} PDF(s) have text that looks like instructions to an AI "
              "(see WARNING above). Review them before verifying their schemes.")
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Build the chat's search index from the official PDFs.")
    p.add_argument("--csv", type=Path, default=CSV)
    p.add_argument("--pdf-dir", type=Path, default=PDF_DIR)
    p.add_argument("--index-dir", type=Path, default=INDEX_DIR)
    p.add_argument("--skip-list", type=Path, default=SKIP_LIST)
    args = p.parse_args(argv)
    try:
        build(args.csv, args.pdf_dir, args.index_dir, read_skip_list(args.skip_list))
    except SchemeDataError as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # rupee signs print on Windows
    sys.exit(main())
