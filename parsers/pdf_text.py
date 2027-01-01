"""Shared PDF → text helper (used by the AI statement extraction fallback)."""

from pathlib import Path


def extract_pdf_text(
    path: Path,
    password: str | None = None,
    max_pages: int = 30,
    max_chars: int = 40000,
) -> str:
    """Return readable text from a (optionally encrypted) PDF, capped in size."""
    import pdfplumber

    chunks: list[str] = []
    with pdfplumber.open(str(path), password=password or None) as pdf:
        for page in pdf.pages[:max_pages]:
            chunks.append(page.extract_text() or "")
            if sum(len(c) for c in chunks) >= max_chars:
                break
    return "\n".join(chunks).strip()[:max_chars]
