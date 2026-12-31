import re

from policypilot.ingest.embedder import embed_query

COLUMNS = "c.id, c.document_id, c.chunk_index, c.section_title, c.page_start, c.page_end, c.content"

# Optional filters. None = search everything.
#   policy_type : only one policy type (health, motor...)
#   doc_ids     : only these documents (chosen by doc_filter.detect_documents from the question)
FILTER = ("(%(policy_type)s::text is null or c.policy_type = %(policy_type)s) "
          "and (%(doc_ids)s::uuid[] is null or c.document_id = any(%(doc_ids)s::uuid[]))")


# 1. VECTOR search: closest meaning (pgvector, cosine distance "<=>")
VECTOR_SQL = f"""
    select {COLUMNS}, 1 - (c.embedding <=> %(qv)s::vector) as score
    from chunks c
    where {FILTER}
    order by c.embedding <=> %(qv)s::vector
    limit %(k)s
"""

# 2. KEYWORD search: exact words, with RARE words counting more (BM25-style weight)
#    - split the question into words (Postgres removes "is", "the", "what"... and cuts words to their root)
#    - weight of a word = ln((N - df + 0.5) / (df + 0.5)), N = all chunks, df = chunks containing that word
#      "cataract" is in 2 chunks -> high weight;  "treatment" is in half of the chunks -> almost zero
#    - score of a chunk = sum of the weights of the question words it contains
KEYWORD_SQL = f"""
    with words as (
        select distinct to_tsquery('simple', quote_literal(w)) as tq
        from unnest(tsvector_to_array(to_tsvector('english', %(q)s))) as w
    ),
    counts as (
        select tq,
               (select count(*) from chunks x where x.fts @@ tq)::numeric as df,
               (select count(*) from chunks)::numeric as n
        from words
    ),
    weights as (
        select tq, greatest(ln((n - df + 0.5) / (df + 0.5)), 0.01) as weight
        from counts
    )
    select {COLUMNS}, sum(w.weight) as score
    from chunks c
    join weights w on c.fts @@ w.tq
    where {FILTER}
    group by c.id
    order by score desc, c.chunk_index
    limit %(k)s
"""


def vector_search(conn, question: str, k: int = 20, policy_type: str | None = None,
                  document_ids: list | None = None) -> list[dict]:
    qv = str(embed_query(question))
    return conn.execute(VECTOR_SQL, {"qv": qv, "k": k, "policy_type": policy_type,
                                     "doc_ids": document_ids}).fetchall()


# Question phrases mean something different from their words: "how long" asks for a duration, and the
# answer says "one year", not "long". Without this, "long" counts as a rare keyword and matches "so long as".
QUESTION_PHRASES = {
    r"\bhow long\b": "period duration year years",
    r"\bhow much\b": "amount limit",
}


# Insurance short forms <-> full words. Documents use both ("PED" in one, "Pre-Existing Disease" in another),
# so a question with one form must also find the other. Short forms of 2 letters only match in CAPITALS
# ("OD", "TP"), so everyday words like "od" or "pa" in a sentence are not changed.
SYNONYMS = {
    "PED": "pre existing disease", "IDV": "insured declared value", "NCB": "no claim bonus",
    "CIS": "customer information sheet", "ROP": "return of premium", "GSV": "guaranteed surrender value",
    "UIN": "unique identification number", "TPA": "third party administrator", "ICU": "intensive care unit",
    "OD": "own damage", "TP": "third party", "SI": "sum insured", "PA": "personal accident", "CB": "cumulative bonus",
}


def expand_synonyms(question: str) -> str:
    """Add the other form of every short form / full phrase found: "PED waiting period" -> "... pre existing disease"."""
    extra = []
    for short, full in SYNONYMS.items():
        short_found = re.search(rf"\b{short}\b", question, flags=0 if len(short) == 2 else re.IGNORECASE)
        full_found = re.search(r"\b" + full.replace(" ", r"[\s-]+") + r"s?\b", question, flags=re.IGNORECASE)
        if short_found:
            extra.append(full)
        elif full_found and len(short) > 2:      # add 3-letter short forms only ("ped", "idv"); 2-letter ones are too common
            extra.append(short.lower())
    return f"{question} {' '.join(extra)}".strip()


def keyword_search(conn, question: str, k: int = 20, policy_type: str | None = None,
                   document_ids: list | None = None) -> list[dict]:
    text = question
    for phrase, meaning in QUESTION_PHRASES.items():
        if re.search(phrase, text, flags=re.IGNORECASE):
            text = re.sub(phrase, " ", text, flags=re.IGNORECASE) + " " + meaning
    # "co-payment" in a question should also find "Copayment" in a PDF: add the joined form of hyphenated words
    joined = " ".join(w.replace("-", "") for w in re.findall(r"\b\w+(?:-\w+)+\b", question))
    text = f"{text} {joined}".strip()
    text = expand_synonyms(text)
    return conn.execute(KEYWORD_SQL, {"q": text, "k": k, "policy_type": policy_type,
                                      "doc_ids": document_ids}).fetchall()


def rrf_merge(vector_hits: list[dict], keyword_hits: list[dict], top_n: int = 10, rrf_k: int = 60,
              reserve: int = 2) -> list[dict]:
    """Reciprocal Rank Fusion: each list gives a chunk 1 / (60 + its rank).
    A chunk near the top of EITHER list ends up high; a chunk high in BOTH lists ends up highest.
    We only use the RANK (position), so the two different score scales don't matter.

    reserve = the top `reserve` chunks of EACH list are always kept in the result.
    Why: plain RRF lets a chunk that is middle-ranked in both lists (e.g. vector #11 + keyword #2)
    beat a chunk that is #1 in only one list. For exact rare words ("overloading") keyword #1 is
    usually the answer, and vector search may not find it at all (golden set Q34, Q36)."""
    merged = {}
    for list_name, hits in (("vector", vector_hits), ("keyword", keyword_hits)):
        for rank, hit in enumerate(hits, start=1):
            item = merged.setdefault(hit["id"], {**hit, "rrf": 0.0, "vector_rank": None, "keyword_rank": None})
            item["rrf"] += 1 / (rrf_k + rank)
            item[f"{list_name}_rank"] = rank
    ranked = sorted(merged.values(), key=lambda x: x["rrf"], reverse=True)

    must_keep = {h["id"] for hits in (vector_hits, keyword_hits) for h in hits[:reserve]}
    chosen = [x for x in ranked if x["id"] in must_keep]                        # reserved first
    chosen += [x for x in ranked if x["id"] not in must_keep][:max(top_n - len(chosen), 0)]
    chosen.sort(key=lambda x: x["rrf"], reverse=True)                           # final order by RRF score
    for item in chosen:
        item.pop("score", None)          # the original scores are not comparable, so drop them
    return chosen[:max(top_n, len(must_keep))]


def hybrid_search(conn, question: str, top_n: int = 5, k: int = 20, policy_type: str | None = None,
                  document_ids: list | None = None) -> list[dict]:
    """Vector top-k + keyword top-k -> merged with RRF -> best top_n chunks."""
    vector_hits = vector_search(conn, question, k, policy_type, document_ids)
    keyword_hits = keyword_search(conn, question, k, policy_type, document_ids)
    return rrf_merge(vector_hits, keyword_hits, top_n)


# 4. NEIGHBOUR EXPANSION: a "[continued]" chunk is the middle of a long clause.
#    The clause's main rule (e.g. "excluded for 24 months") is in the chunk where the clause STARTS,
#    so we also fetch that chunk: the nearest earlier chunk of the same document that is not "[continued]".
CLAUSE_START_SQL = f"""
    select {COLUMNS}
    from chunks c
    where c.document_id = %(doc)s
      and c.chunk_index < %(idx)s
      and left(c.content, 11) <> '[continued]'
    order by c.chunk_index desc
    limit 1
"""


def expand_neighbours(conn, hits: list[dict]) -> list[dict]:
    """For every "[continued]" hit, put the start of its clause just before it (once, no duplicates)."""
    present = {h["id"] for h in hits}
    result = []
    for hit in hits:
        if hit["content"].startswith("[continued]"):
            start = conn.execute(CLAUSE_START_SQL, {"doc": hit["document_id"], "idx": hit["chunk_index"]}).fetchone()
            if start and start["id"] not in present:
                start["added_for"] = hit["chunk_index"]      # remember WHY it was added
                result.append(start)
                present.add(start["id"])
        result.append(hit)
    return result


# A question that names the Customer Information Sheet wants THAT part. In some files the CIS is a few pages
# inside the policy wording (SBI p1-2, ICICI "Annexure B"), so the document filter alone cannot target it.
NAMED_PART = re.compile(r"\b(customer information sheet|CIS)\b", re.IGNORECASE)


def part_search(conn, search_text: str, document_ids: list, top_n: int = 2) -> list[dict]:
    """Best keyword chunks from the Customer Information Sheet pages of the chosen documents (D67).
    CIS pages = pages of chunks that mention "Customer Information Sheet", plus the page after."""
    rows = conn.execute(
        "select document_id, page_start, page_end from chunks where document_id = any(%s::uuid[]) "
        "and content ilike '%%customer information sheet%%'", (document_ids,)).fetchall()
    pages = {(r["document_id"], p) for r in rows for p in range(r["page_start"], r["page_end"] + 2)}
    hits = keyword_search(conn, search_text, k=100, document_ids=document_ids)
    return [h for h in hits if (h["document_id"], h["page_start"]) in pages][:top_n]


def compare_search(conn, search_text: str, document_ids: list, per_document: int = 3) -> list[dict]:
    """Comparison question (D65): one search PER document, so each side is present, plus each document's first
    2 chunks (title, UIN, and what the policy covers). One search over all documents often returns only one side."""
    hits, seen = [], set()
    for document_id in document_ids:
        first = conn.execute(f"select {COLUMNS}, 0.0 as score from chunks c where c.document_id = %s "
                             "order by c.chunk_index limit 2", (document_id,)).fetchall()
        for hit in first + hybrid_search(conn, search_text, top_n=per_document, document_ids=[document_id]):
            if hit["id"] not in seen:
                seen.add(hit["id"])
                hits.append(hit)
    return hits


def retrieve(conn, question: str, top_n: int = 5, candidates: int = 20,
             policy_type: str | None = None, use_reranker: bool = False,
             use_neighbours: bool = True, use_doc_filter: bool = True, use_expansion: bool | None = None) -> list[dict]:
    """The full retrieval step:
    0. document filter - ON by default: if the question names an insurer/product, search only those documents
    1. hybrid search (vector + keyword, merged with RRF)
    2. reranker - OFF by default: ~20 s per question on CPU and no clear gain on our first test (D37)
    3. neighbour expansion - ON by default: adds the start of a clause for "[continued]" chunks
       (so the result can have a few more than top_n chunks)."""
    document_ids, search_text, comparison = None, question, False

    # A UIN typed in the question = search ONLY that exact document version (D74). Unknown UIN -> no sources.
    from policypilot.ingest.identity import UIN
    asked_uin = UIN.search(question)
    if asked_uin:
        rows = conn.execute("select id from documents where uin = %s and status = 'indexed'",
                            (asked_uin.group(1),)).fetchall()
        if not rows:
            return []
        document_ids = [r["id"] for r in rows]
        uin = re.escape(asked_uin.group(1))
        search_text = re.sub(rf"\(?\s*(UIN[:\s]*)?{uin}\s*\)?", " ", question).strip()    # "...? (UIN 101N189V03)" -> "...?"
        use_doc_filter = False

    if use_doc_filter:
        from policypilot.retrieval.doc_filter import detect_documents
        found = detect_documents(conn, question)
        if found:
            document_ids, search_text = found["document_ids"], found["search_text"]   # names removed
            comparison = found.get("comparison", False)

    if comparison:
        hits = compare_search(conn, search_text, document_ids)
    else:
        hits = hybrid_search(conn, search_text, top_n=candidates if use_reranker else top_n,
                             policy_type=policy_type, document_ids=document_ids)
        # Second search with the question in document vocabulary (D74, flag QUERY_EXPANSION_ENABLED, off by default)
        from policypilot.retrieval.query_expansion import enabled, expand_query
        expanded = expand_query(search_text) if (use_expansion if use_expansion is not None else enabled()) else None
        if expanded and not use_reranker:
            extra = hybrid_search(conn, expanded, top_n=top_n, policy_type=policy_type, document_ids=document_ids)
            hits = rrf_merge(hits, extra, top_n=top_n, reserve=2)    # the top 2 of each search are always kept
    if document_ids and NAMED_PART.search(question):       # add the named part's best chunks (D67)
        seen = {h["id"] for h in hits}
        hits += [h for h in part_search(conn, search_text, document_ids) if h["id"] not in seen]
    for position, hit in enumerate(hits, start=1):
        hit["hybrid_rank"] = position

    if use_reranker:
        from policypilot.retrieval.reranker import rerank   # only loaded (1 GB model) when actually used
        hits = rerank(question, hits, top_n)

    if use_neighbours:
        hits = expand_neighbours(conn, hits)
    return hits