"""Read the text of a PDF page by page (pypdf), and spot scanned PDFs.

Used by tools/draft_row.py now and by the search index in phase 5.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MIN_CHARS_PER_PAGE = 40  # fewer letters than this on most pages means a scan


class PdfTextError(Exception):
    """The PDF cannot be used, with a message safe to show."""


def read_pages(path: Path) -> list[str]:
    """Return the text of each page; index 0 is page 1.

    Raises PdfTextError for unreadable, locked or scanned PDFs, instead of
    returning empty text that would later look like "the PDF says nothing".
    """
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise PdfTextError(f"{path.name} is password-protected. Save an unlocked copy.")
        pages = [(page.extract_text() or "") for page in reader.pages]
    except PdfTextError:
        raise
    except (PdfReadError, OSError, ValueError) as e:
        raise PdfTextError(f"{path.name} could not be read as a PDF ({type(e).__name__}).") from None

    if not pages:
        raise PdfTextError(f"{path.name} has no pages.")
    letters = [sum(ch.isalpha() for ch in p) for p in pages]
    thin = sum(1 for n in letters if n < MIN_CHARS_PER_PAGE)
    if thin > len(pages) / 2:
        raise PdfTextError(
            f"{path.name} looks scanned: {thin} of {len(pages)} pages have almost no text "
            "that can be read. Use an official text version, or leave this scheme for later."
        )
    return pages


def normalise(text: str) -> str:
    """Make text comparable: fold quotes and dashes, join hyphenated line breaks,
    collapse spaces, lowercase."""
    text = unicodedata.normalize("NFKC", text)
    text = (text.replace("\u2018", "'").replace("\u2019", "'")
                .replace("\u201c", '"').replace("\u201d", '"')
                .replace("\u2013", "-").replace("\u2014", "-").replace("\u00a0", " "))
    text = re.sub(r"-\s*\n\s*", "", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _words(text: str) -> str:
    """Letters and digits only. Symbols and punctuation are where OCR text
    layers go wrong most (the rupee sign read as '{', quotes, dashes)."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]|_", " ", normalise(text))).strip()


def quote_on_page(quote: str, page_text: str) -> bool:
    """True if the quote's words and numbers appear, in order, on the page.
    Every letter and digit must match; only symbols and spacing may differ."""
    q = _words(quote)
    return bool(q) and f" {q} " in f" {_words(page_text)} "
