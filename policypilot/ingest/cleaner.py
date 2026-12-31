import re
import unicodedata
from collections import Counter

BOILERPLATE_PATTERNS = [
    r"^Registered Office\s*:",
    r"^Corporate Office\s*:",
    r"^« Email",
    r"^STAR HEALTH AND ALLIED INSURANCE COMPANY LIMITED$",
    r"^STAR COMPREHENSIVE INSURANCE POLICY$",
    r"^Unique Identification No\.:\s*\S+$",
]


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[-]", "-", text)
    text = re.sub(r"(?m)^ü ", "- ", text)
    # invisible control characters (e.g. NUL \x00) that some PDFs contain; Postgres refuses to store NUL
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    return text


def mask_digits(line: str) -> str:
    return re.sub(r"\d+", "#", line.strip())


def can_be_footer(line: str) -> bool:
    s = line.strip()
    return len(s) >= 15 and sum(ch.isalpha() for ch in s) >= 5


def find_repeated_lines(pages, min_share=0.3):
    counts = Counter()
    for p in pages:
        counts.update({mask_digits(l) for l in p["text"].splitlines() if can_be_footer(l)})
    limit = max(2, int(len(pages) * min_share))
    return {line for line, count in counts.items() if count >= limit}


def clean_pages(pages):
    pages = [{"page": p["page"], "text": normalize(p["text"]),
              "bold_lines": [normalize(l).strip() for l in p.get("bold_lines", [])]} for p in pages]
    repeated = find_repeated_lines(pages)
    cleaned = []
    for p in pages:
        kept, removed = [], []
        previous_removed = False
        for line in p["text"].splitlines():
            if not line.strip():
                continue
            is_footer = can_be_footer(line) and mask_digits(line) in repeated
            is_boilerplate = any(re.match(pat, line.strip()) for pat in BOILERPLATE_PATTERNS)
            is_continuation = previous_removed and line.startswith(" ")
            if is_footer or is_boilerplate or is_continuation:
                removed.append(line.strip()); previous_removed = True
            else:
                kept.append(line.rstrip()); previous_removed = False
        cleaned.append({"page": p["page"], "text": "\n".join(kept), "removed": removed,
                        "bold_lines": p["bold_lines"]})          # passed on for the chunker's heading detection
    return cleaned