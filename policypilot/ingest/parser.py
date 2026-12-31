import re

from pypdf import PdfReader

BOLD_FONT = re.compile(r"bold|black|heavy|semibold|demi", re.IGNORECASE)   # "Mulish-Bold", "Times New Roman,Bold"


def squash(text: str) -> str:
    """Text without spaces, for comparing the same words split differently."""
    return re.sub(r"\s+", "", text)


def parse_pdf(path: str) -> list[dict]:
    """Read a text PDF page by page.
    Returns [{"page": 1, "text": "...", "bold_lines": ["SECTION I - LOSS OF OR DAMAGE ...", ...]}, ...]
    bold_lines = lines printed entirely in a bold font (heading candidates for the chunker)."""
    reader = PdfReader(path)
    pages = []
    for number, page in enumerate(reader.pages, start=1):
        runs = []                                   # (text, is_bold) for every piece of text pypdf reads

        def visitor(text, cm, tm, font, size):
            if text and text.strip():
                name = str((font or {}).get("/BaseFont", "")) if font else ""
                runs.append((text, bool(BOLD_FONT.search(name))))

        text = page.extract_text(visitor_text=visitor) or ""

        # join neighbouring bold pieces into bold "segments"
        segments, current = [], ""
        for piece, bold in runs:
            if bold:
                current += piece
            elif current:
                segments.append(squash(current))
                current = ""
        if current:
            segments.append(squash(current))

        # a line is bold when its whole text appears inside one bold segment
        bold_lines = []
        for line in text.splitlines():
            key = squash(line)
            if len(key) >= 3 and any(key in seg for seg in segments):
                bold_lines.append(line.strip())

        pages.append({"page": number, "text": text, "bold_lines": bold_lines})
    return pages