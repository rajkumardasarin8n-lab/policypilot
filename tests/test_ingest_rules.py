"""Cleaning and heading rules used while indexing."""
from policypilot.ingest.chunker import heading_level, is_bold_heading
from policypilot.ingest.cleaner import normalize


def test_normalize_removes_nul_and_control_characters():
    """D33: NUL bytes made 2 ICICI PDFs fail to index."""
    assert "\x00" not in normalize("Section\x00 I\x07 cover")


def test_numbered_bold_heading_is_recognised():
    assert is_bold_heading("9.3. Copayment")
    assert is_bold_heading("SECTION I - LOSS OF OR DAMAGE")


def test_addresses_and_ids_are_not_headings():
    assert not is_bold_heading("Registered Office: 1st Floor, Mumbai")
    assert not is_bold_heading("UIN: IRDAN115RP0013V01200203")


def test_heading_levels():
    assert heading_level("SECTION II") == 0
    assert heading_level("9. Claims") == 1
    assert heading_level("9.3. Copayment") == 2


# ---------- batch 4 (D71): headings the first rules missed ----------
from policypilot.ingest.chunker import chunk_pages, is_list_heading


def test_roman_and_lettered_headings():
    assert is_bold_heading("II.a  Cumulative Bonus (CB)")
    assert is_bold_heading("II. Compulsory Deductible")
    assert is_bold_heading("A. PREAMBLE")                     # one word, but lettered
    assert heading_level("II.a  Cumulative Bonus (CB)") == 1  # replaces the numbered heading before it


def test_roman_list_items_are_not_headings():
    assert not is_bold_heading("I. Oncology:")
    assert not is_bold_heading("I. For use with Package Policies.")


def test_list_heading_only_when_a_list_follows():
    assert is_list_heading("Applicability of coverage", "a. Section I (Act Liability) for three years")
    assert not is_list_heading("Applicability of coverage", "The policy covers ...")        # no list after it
    assert not is_list_heading("ICICI Lombard General Insurance Company Limited", "a. Section I")
    assert not is_list_heading("Notes:", "i. something")


def test_buried_clause_gets_its_own_chunk():
    """PP-040: 'Applicability of coverage' was hidden at the end of a long preamble chunk."""
    text = ("CHAPTER 1 - POLICY PERIOD\nWhereas the insured has paid the premium.\nApplicability of coverage\n"
            "a. Section I (Act Liability) for three years from the risk start date.\n"
            "b. Section IV (Own Damage) for one year from the risk start date.\nNOW THIS POLICY WITNESSETH\n"
            "That subject to the Terms.")
    pages = [{"page": 1, "text": text, "bold_lines": ["CHAPTER 1 - POLICY PERIOD", "Applicability of coverage",
                                                       "NOW THIS POLICY WITNESSETH"]}]
    chunks = chunk_pages(pages, count_tokens=lambda t: len(t.split()))
    coverage = [c for c in chunks if c["text"].startswith("Applicability of coverage")]
    assert coverage and coverage[0]["section"] == "CHAPTER 1 - POLICY PERIOD > Applicability of coverage"


def test_numbered_definitions_start_their_own_block():
    """Each numbered definition is its own block (blocks are then packed into chunks up to the size limit)."""
    from policypilot.ingest.chunker import split_into_blocks
    text = ("I. Standard Definitions\n1. Accident means a sudden event.\n2. Hospital means an institution.\n"
            "3. Grace Period: means the time after the due date.")
    blocks = split_into_blocks([{"page": 1, "text": text, "bold_lines": ["I. Standard Definitions"]}])
    assert [b["lines"][-1][1][:3] for b in blocks] == ["1. ", "2. ", "3. "]
    assert all(b["section"] == "I. Standard Definitions" for b in blocks)