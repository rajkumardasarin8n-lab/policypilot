import re

MAX_CHARS = 1500   # character limit per chunk
MAX_TOKENS = 450   # token limit: bge reads max 512 tokens; we keep room for the "policy | section" header

# ---------------------------------------------------------------------------
# 1. Main headings: they set the "section" label for the chunks that follow
# ---------------------------------------------------------------------------
MAIN_HEADING = re.compile(
    r"^(PREAMBLE"
    r"|[IVX]+\.\s+[A-Z][A-Z ]+"                               # I. DEFINITIONS, II. COVERAGE ...
    r"|(STANDARD|SPECIFIC) (DEFINITIONS|EXCLUSIONS|CONDITIONS)"
    r"|ILLUSTRATION OF BENEFITS"
    r"|List of Insurance Ombudsman"
    r"|ITEMS THAT ARE TO BE SUBSUMED INTO [A-Z ]+"
    r"|Section \d+\s+(-\s+)?[A-Z][A-Za-z /&()\-]{2,70}"       # Section 1 Hospitalization ...
    r"|Scenario – \d+)$"
)
SECTION_NUMBER = re.compile(r"^Section (\d+)")

# ---------------------------------------------------------------------------
# 2. Where a new "block" (one complete idea) starts inside a section
# ---------------------------------------------------------------------------
DEFINITION_START = re.compile(r"^[A-Z][A-Za-z0-9 /\-()&'’.]{1,60}\S:\s?\S")   # "Hospital: A hospital means ..."
CLAUSE_START = re.compile(r"^\d{1,2}\.?\s+[A-Z]")                              # "2. Claim Settlement", "8 Portability"
CITY_START = re.compile(r"^[A-Z]{4,}$")                                       # "AHMEDABAD" (ombudsman list)

# ---------------------------------------------------------------------------
# 1b. Headings of OTHER insurers: bold lines (the parser marks them), with strict filters
#     Used only for documents where the Star rules above find fewer than STAR_MIN headings.
# ---------------------------------------------------------------------------
STAR_MIN = 5
NUMBERED = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*)\.?\s+\S")                 # "9.", "9.3.", "3.2.14", "21. IMT"
KEYWORD = re.compile(r"^(SECTION|Section|CHAPTER|Chapter|PART|Part|ANNEXURE|Annexure|SCHEDULE|Schedule|APPENDIX|Appendix)"
                     r"\s+([IVXLC]+|\d+|[A-Z])\b")                              # "SECTION I", "Part B" (not "part of ...")
PLAIN_NUMBERED = re.compile(r"^(\d{1,2}\.\s|\d{1,2}(\.\d{1,2})+\.?\s)")       # "3. ", "9.1 ", "9.1. " (not "1 BABY CHARGES")
NOT_HEADING = re.compile(r"address|toll free|website|e-?mail|\bcin\b|\buin\b|irda|reg\. ?no|registered office|"
                         r"\bfax\b|\btel\b|phone|%|\brs\.?\b|₹", re.IGNORECASE)

# ---------------------------------------------------------------------------
# 3. Safe places to cut a long block (never in the middle of a sentence)
# ---------------------------------------------------------------------------
# Batch 4 (D71): headings the first rules missed
ROMAN = re.compile(r"^([IVX]{1,4})((?:\.[a-z0-9]{1,2})*)\.?\s+[A-Za-z(]")      # "II.a Cumulative Bonus (CB)", "II. Compulsory Deductible"
LETTERED = re.compile(r"^[A-Z](?:\.[IVX]{1,4})?\.\s+[A-Z]")                       # "A. PREAMBLE", "B.I. PREAMBLE"
COMPANY = re.compile(r"\b(limited|ltd|company|corporation)\b", re.IGNORECASE)
LIST_ITEM = re.compile(r"^(\(?[a-zA-Z]\)|[a-zA-Z]\.|\(?[ivx]+\)|[ivx]+\.|\d{1,2}\.|-)\s")
TABLE_ROW = re.compile(r"^\d[\d,]*(/-)?\s+(\S*\d|[A-Z]{2,}|to\s)")   # "5,00,000/- 1,25,000/-" or "1 BABY CHARGES", not "60 days prior..."


def is_main_heading(line: str) -> bool:
    return bool(MAIN_HEADING.match(line.strip()))


def starts_block(line: str, section: str) -> bool:
    s = line.strip()
    if "DEFINITION" in section.upper():
        # "Hospital: A hospital means ..." or a numbered definition "12. Day Care Treatment means ..." (D71)
        numbered_definition = CLAUSE_START.match(s) and re.search(r"\b(means|refers to)\b|:", s[:90])
        return bool(DEFINITION_START.match(s) or numbered_definition) and not s.startswith("Note")
    if section == "List of Insurance Ombudsman":
        return bool(CITY_START.match(s))
    return bool(CLAUSE_START.match(s))


def ends_sentence(line: str) -> bool:
    return line.rstrip().endswith((".", ";", ":"))


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def is_all_caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 5 and sum(c.isupper() for c in letters) / len(letters) > 0.85


def is_bold_heading(text: str) -> bool:
    """Is this bold text a real heading (not a table header, list marker or address label)?"""
    s = text.strip()
    words = re.findall(r"[A-Za-z]{2,}", s)
    one_word_ok = (NUMBERED.match(s) or ROMAN.match(s) or LETTERED.match(s)) and re.search(r"[A-Za-z]{4,}", s)
    min_words = 1 if one_word_ok else 2               # "9.3. Copayment", "A. PREAMBLE" are headings
    if not (6 <= len(s) <= 140) or len(words) < min_words or NOT_HEADING.search(s):
        return False
    if sum(c.isdigit() for c in s) > 0.3 * len(s):
        return False
    if ROMAN.match(s):
        return not s.endswith((":", "."))             # "I. Oncology:" / "I. For use with Package Policies." are list items
    return bool(NUMBERED.match(s) or KEYWORD.match(s) or is_all_caps(s))


def is_list_heading(text: str, next_line: str) -> bool:
    """A short mixed-case bold line that introduces a list: "Applicability of coverage" + "a. Section I ...".
    Only with the list right after it - bold table labels and repeated company names are not headings."""
    s = text.strip()
    words = s.split()
    return (2 <= len(words) <= 6 and s[0].isupper() and not is_all_caps(s) and not re.search(r"\d", s)
            and not s.endswith((":", ".", ",", ";")) and not NOT_HEADING.search(s) and not COMPANY.search(s)
            and bool(re.match(r"^(\(?[a-z]\)|[a-z]\.|\(?[ivx]+\)|[ivx]+\.)\s", next_line.strip())))


def is_plain_heading(text: str) -> bool:
    """A numbered ALL-CAPS line is a heading even when it is not bold: "3. DEFINITIONS", "4. COVERAGE"."""
    s = text.strip()
    return (bool(PLAIN_NUMBERED.match(s)) and is_all_caps(s) and len(s) <= 80
            and not NOT_HEADING.search(s) and sum(c.isdigit() for c in s) <= 0.3 * len(s))


def heading_level(text: str) -> int:
    """0 = SECTION/PART/CHAPTER, 1 = main heading (also roman "II.a" and lettered "A."), 2/3 = sub-headings.
    "SECTION C. WAITING PERIOD" -> 0, "4. Exclusions" -> 1, "3.2. Optional Benefits" -> 2, "3.2.14 Air Ambulance" -> 3."""
    if KEYWORD.match(text):
        return 0
    m = NUMBERED.match(text)
    if m:
        return min(len(m.group(1).split(".")), 3)
    # A roman heading ("II.a Cumulative Bonus") starts a new topic: level 1, so it replaces the numbered heading
    # before it instead of nesting under it ("5. Post Hospitalisation > II.a ..." would be a wrong label).
    return 1


def uses_star_rules(pages: list[dict]) -> bool:
    count = sum(is_main_heading(l) for p in pages for l in p["text"].splitlines())
    return count >= STAR_MIN


def split_into_blocks(pages: list[dict]) -> list[dict]:
    """Walk through all lines in order and group them into blocks (one complete idea each)."""
    if not uses_star_rules(pages):
        return split_into_blocks_by_bold(pages)
    blocks = []
    section = ""
    section_before_table = None      # remembers the real section while a table title is active
    highest_section = 0
    current = None

    def close():
        if current and current["lines"]:
            blocks.append(current)

    for page in pages:
        # A table title (e.g. "Section 5 Hospital Cash" printed again above its table)
        # only applies until the end of its page; then we go back to the real section.
        if section_before_table is not None:
            close()
            section, section_before_table = section_before_table, None
            current = {"section": section, "lines": []}

        lines = [l.strip() for l in page["text"].splitlines() if l.strip()]
        for i, line in enumerate(lines):

            # A page that starts in the middle of a sentence continues an earlier, unfinished block
            if i == 0 and line[0].islower():
                candidates = blocks + ([current] if current else [])
                target = next((b for b in reversed(candidates)
                               if b["lines"] and not ends_sentence(b["lines"][-1][1])), None)
                if target is not None:
                    target["lines"].append((page["page"], line))
                    continue

            if is_main_heading(line):
                close()
                number = SECTION_NUMBER.match(line)
                if number and int(number.group(1)) < highest_section:
                    section_before_table = section_before_table or section   # repeated title = table title
                elif number:
                    highest_section = int(number.group(1))
                section = line
                current = {"section": section, "lines": []}
                continue

            # A numbered line right after "includes:" or "Note:" is a list item of that block, not a new clause
            follows_colon = current is not None and current["lines"] and current["lines"][-1][1].endswith(":")
            if current is None or (starts_block(line, section) and not follows_colon):
                close()
                current = {"section": section, "lines": []}
            current["lines"].append((page["page"], line))
    close()
    return blocks


def split_into_blocks_by_bold(pages: list[dict]) -> list[dict]:
    """Same idea as split_into_blocks, for other insurers: sections come from bold headings
    (or numbered ALL-CAPS lines). The section label is the heading path,
    e.g. "3. Benefits > 3.2. Optional Benefits > 3.2.14 Air Ambulance cover".
    The heading line stays in the chunk text, and a heading is never a chunk on its own:
    it is joined to the text that follows it."""
    blocks, stack, section, current = [], [], "", None

    def close():
        if current and current["lines"]:
            blocks.append(current)

    def start_heading(page_no, heading, level=None):
        nonlocal current, stack, section
        carried = current["lines"] if current and current.get("heading_only") else []   # heading followed by heading
        if not carried:
            close()
        level = heading_level(heading) if level is None else level
        stack = [(l, h) for l, h in stack if l < level] + [(level, heading[:90])]
        section = " > ".join(h for _, h in stack)
        if len(section) > 200:                                   # very deep paths: keep the most specific end
            section = "... " + section[-196:]
        current = {"section": section, "lines": carried + [(page_no, heading)], "heading_only": True}

    for page in pages:
        bold = {squash(l) for l in page.get("bold_lines", [])}
        lines = [l.strip() for l in page["text"].splitlines() if l.strip()]
        i = 0
        while i < len(lines):
            line = lines[i]

            if i == 0 and line[0].islower():                    # page starts mid-sentence: continue the old block
                candidates = blocks + ([current] if current else [])
                target = next((b for b in reversed(candidates)
                               if b["lines"] and not ends_sentence(b["lines"][-1][1])), None)
                if target is not None:
                    target["lines"].append((page["page"], line))
                    target["heading_only"] = False
                    i += 1
                    continue

            if squash(line) in bold:
                # join a heading that wraps onto the next line(s): "SECTION I - LOSS OF OR DAMAGE TO THE VEHICLE" + "INSURED"
                j = i + 1
                while (j < len(lines) and squash(lines[j]) in bold and not NUMBERED.match(lines[j])
                       and len(" ".join(lines[i:j + 1])) <= 140):
                    j += 1
                heading = " ".join(lines[i:j])
                if is_bold_heading(heading):
                    start_heading(page["page"], heading)
                    i = j
                    continue
                if j < len(lines) and is_list_heading(heading, lines[j]):     # one level below the current heading
                    start_heading(page["page"], heading, level=min((stack[-1][0] + 1) if stack else 1, 3))
                    i = j
                    continue

            if is_plain_heading(line):
                start_heading(page["page"], line)
                i += 1
                continue

            follows_colon = current is not None and current["lines"] and current["lines"][-1][1].endswith(":")
            heading_waiting = current is not None and current.get("heading_only")
            if current is None or (starts_block(line, section) and not follows_colon and not heading_waiting):
                close()
                current = {"section": section, "lines": []}
            current["lines"].append((page["page"], line))
            current["heading_only"] = False
            i += 1
    close()
    return blocks


def safe_cut(lines: list, i: int) -> bool:
    """Is it safe to start a new chunk at line i? (a list item, a table row, or right after a full stop)"""
    text = lines[i][1]
    previous = lines[i - 1][1]
    return bool(LIST_ITEM.match(text) or TABLE_ROW.match(text) or previous.endswith((".", ";")))


def make_size_check(max_chars: int, max_tokens: int, count_tokens):
    """Returns a function that says whether some lines are too big for one chunk.
    Too big = more than max_chars characters, OR more than max_tokens tokens (if a token counter is given)."""
    def too_big(lines: list) -> bool:
        text = "\n".join(t for _, t in lines)
        if len(text) > max_chars:
            return True
        return count_tokens is not None and count_tokens(text) > max_tokens
    return too_big


TOP_ITEM = re.compile(r"^([A-Z]\.|\d{1,2}\.)\s")   # "D. Road ambulance", "3. 30-day waiting period"


def find_cut(lines: list) -> int:
    """Where to cut: best is just before a top-level item (in the second half of the piece),
    otherwise any safe place, otherwise at the end."""
    half = len(lines) // 2
    for j in range(len(lines) - 1, max(half, 1) - 1, -1):
        if TOP_ITEM.match(lines[j][1]):
            return j
    return next((j for j in range(len(lines) - 1, 0, -1) if safe_cut(lines, j)), len(lines))


def split_long_block(block: dict, too_big) -> list[list]:
    """Cut a block that is too long into pieces, only at safe places.
    Every piece after the first starts with the block's title, so it keeps its context."""
    title = block["lines"][0][1][:120]
    header = (block["lines"][0][0], f"[continued] {title}")
    pieces, current = [], []
    for item in block["lines"]:
        candidate = current + [item]
        if pieces:                                   # later pieces will get the "[continued]" line on top
            candidate = [header] + candidate
        if current and too_big(candidate):
            cut = find_cut(current)
            pieces.append(current[:cut])
            current = current[cut:]
        current.append(item)
    if current:
        pieces.append(current)

    for piece in pieces[1:]:
        piece.insert(0, (piece[0][0], header[1]))
    return pieces


def chunk_pages(pages: list[dict], max_chars: int = MAX_CHARS,
                max_tokens: int = MAX_TOKENS, count_tokens=None) -> list[dict]:
    """Blocks -> chunks. Small blocks in the same section are packed together; big ones are cut safely.
    Pass count_tokens (from the embedder) so no chunk goes over the embedding model's token limit."""
    too_big = make_size_check(max_chars, max_tokens, count_tokens)
    chunks = []
    buffer, buffer_section = [], None

    def flush():
        nonlocal buffer
        if buffer:
            chunks.append({
                "section": buffer_section,
                "page_start": min(p for p, _ in buffer),
                "page_end": max(p for p, _ in buffer),
                "text": "\n".join(t for _, t in buffer),
            })
        buffer = []

    for block in split_into_blocks(pages):
        if block["section"] != buffer_section or too_big(buffer + block["lines"]):
            flush()
            buffer_section = block["section"]

        if too_big(block["lines"]):
            for piece in split_long_block(block, too_big):
                buffer = piece
                flush()
        else:
            buffer.extend(block["lines"])
    flush()

    for i, c in enumerate(chunks):
        c["chunk_index"] = i
    return chunks