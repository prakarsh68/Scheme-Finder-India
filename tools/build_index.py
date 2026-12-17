"""Build the chat's search index from the official PDFs.

    python -m tools.build_index

Every PDF named in the pdf_file column of data/schemes.csv is read from
data/pdfs/, split into passages and stored in data/index/: always in SQLite
FTS5 (keyword search, no key or internet needed), and also embedded with
Gemini into Chroma (meaning search) when a key is set and CHAT_MODE is not
"passages". Without embeddings the chat shows exact passages instead of AI
answers. Drafts are
indexed too, so a scheme can be searched as soon as it is verified; the chat
only ever searches verified schemes. Scanned or unreadable PDFs are reported
and left out, never indexed as empty text.

The index is rebuilt from scratch each time. Run it again after adding a PDF.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from app.gemini import Gemini, GeminiError
from app.rag import INDEX_DIR, PDF_DIR, Index, chat_mode
from app.schemes import SchemeDataError, validate_file

ROOT = Path(__file__).resolve().parent.parent
CSV = ROOT / "data" / "schemes.csv"


def pdfs_in_csv(csv_path: Path, pdf_dir: Path) -> list[tuple[str, Path]]:
    schemes, issues = validate_file(csv_path)
    if issues:
        raise SchemeDataError(csv_path, issues)
    names = dict.fromkeys(s.pdf_file for s in schemes if s.pdf_file)
    return [(name, pdf_dir / name) for name in names]


def build(csv_path: Path, pdf_dir: Path, index_dir: Path, embedder) -> list[dict]:
    pdfs = pdfs_in_csv(csv_path, pdf_dir)
    print(f"Indexing {len(pdfs)} PDF(s) named in {csv_path.name}:")
    report = Index(index_dir).build(pdfs, embedder)

    named = {name for name, _ in pdfs}
    extra = sorted(p.name for p in pdf_dir.glob("*.pdf") if p.name not in named)
    if extra:
        print(f"Not indexed, because no row in {csv_path.name} names them: {', '.join(extra)}")
    problems = [r for r in report if r["status"] != "indexed"]
    total = sum(r["passages"] for r in report)
    print(f"Done: {total} passages from {len(report) - len(problems)} PDF(s) in {index_dir}.")
    if problems:
        print(f"{len(problems)} PDF(s) could not be indexed; the chat will say so for those schemes.")
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Build the chat's search index from the official PDFs.")
    p.add_argument("--csv", type=Path, default=CSV)
    p.add_argument("--pdf-dir", type=Path, default=PDF_DIR)
    p.add_argument("--index-dir", type=Path, default=INDEX_DIR)
    args = p.parse_args(argv)
    load_dotenv(ROOT / ".env")
    embedder = None
    if chat_mode() != "passages":
        try:
            embedder = Gemini()
        except GeminiError as e:
            print(f"No meaning search: {e}")
    try:
        build(args.csv, args.pdf_dir, args.index_dir, embedder)
    except SchemeDataError as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # rupee signs print on Windows
    sys.exit(main())
