# PolicyPilot: Decision Log

Why each choice was made, what was rejected, and how to explain it in an interview.
Add a new entry every time we change direction.

Last updated: 14 Dec 2026

---

## 1. Project and domain

### D1. Build an insurance-domain RAG ("PolicyPilot")
- **Decision:** An assistant that answers insurance policy and claims questions with page-level citations.
- **Why:** Connects to my 3.6 years supporting an enterprise insurance application at Capgemini. A domain story beats a generic chatbot.
- **Interview:** "I supported insurance systems in production, so I built the AI layer I wished we had."

### D2. Enterprise features, not a tutorial RAG
- **Decision:** Hybrid search, reranking, metadata filters, role-based access, PII redaction, evaluation, tracing, API, Docker.
- **Why:** Recruiters can tell the difference between a demo and a system.

### D3. Plan extended from 10 to 12 days
- **Decision:** Added Foundation Day A (Python) and Foundation Day B (Python + database) before Day 1.
- **Why:** I'm new to Python. Learning the language and RAG at the same time would slow both down. My Java background (OOP, APIs, SQL) transfers.

---

## 2. Tech stack

### D4. Free stack now, Amazon Bedrock later (via a provider interface)
- **Decision:** Build on free tools; plug in Bedrock on Day 9 using AWS Free Tier credits.
- **Rejected:** Bedrock from day 1 (not free; credits are for new accounts only and expire).
- **Why:** Stay at ₹0 while still being able to say "runs on Bedrock". A `LLMProvider` interface means switching provider is a config change.
- **Interview:** "Enterprises avoid vendor lock-in, so the model provider sits behind an interface."

### D5. Embeddings: `BAAI/bge-small-en-v1.5` (Hugging Face, runs locally)
- **Rejected:** `all-MiniLM-L6-v2` (the most popular one).
- **Why:** Same size (384 numbers per chunk) but trained for retrieval, so it finds the right chunks more often. Free, no API calls.
- **Note:** The `vector(384)` column must match the model's output size. A different model means a different size and a full re-embed.

### D6. Vector database: Supabase Postgres + pgvector
- **Rejected:** Qdrant.
- **Why:** One database for vectors, text, metadata, keyword search (Postgres full-text) and access rules (Row Level Security). I already know Supabase and SQL.
- **Limits to know:** Free plan = 500 MB database per project, 2 active projects, pauses after a week of no activity.

### D7. LLM: Gemini primary, Groq fallback
- **Model:** `gemini-3.5-flash-lite` (confirmed working on my free key).
- **Why:** Both have free tiers. Groq reportedly cut its free tier to 100 requests per model per day from 14 Dec 2026, so Gemini is primary and the code falls back on a rate-limit (429) error.

### D8. PDF parsing: Docling (+ Tesseract/EasyOCR for OCR) — ⚠️ CHANGED, see D24
- **Original decision:** Docling for everything. **Rejected:** PyMuPDF alone (AGPL licence, which many enterprises avoid).
- **What happened:** tested on the Star PDF, Docling mixed up the two-column page order. Now pypdf for text pages, Docling only for OCR (D24).
- **Lesson:** choose tools by testing on your own documents, not by their feature list.

### D9. Other free tools
- **Evaluation:** RAGAS + my own golden question set (judge calls use the Gemini quota).
- **Tracing:** Langfuse (free Hobby plan or self-hosted).
- **Guardrails:** Microsoft Presidio (PII) + LLM Guard (prompt injection).
- **Cache:** Redis in Docker. **API:** FastAPI. **UI:** Streamlit.

---

## 3. Architecture

### D10. LangGraph for the query flow; LangChain for components; plain Python for indexing
- **Why LangGraph:** The question flow needs branches (route by intent), loops (rewrite the question and retry once) and safe stops ("not found in policy"). A graph handles this cleanly, like an IBM BPM process.
- **Why LangChain:** Ready-made parts (model wrappers, loaders, splitters, retrievers) used *inside* graph nodes.
- **Why not LangGraph for indexing:** Indexing is a straight batch job with no decisions. Plain Python functions (run by a scheduler in production) are the right tool.
- **Interview:** "I used the right tool for each pipeline."

### D11. Build the indexing pipeline first
- **Why:** Retrieval can only search what has been indexed. An empty database has nothing to retrieve.

### D12. What the LLM does vs what retrieval does
- **Retrieval** (embedding model + database) *finds* the relevant chunks. No LLM needed.
- **The LLM** *reads* those chunks and *writes* the answer: understands the question, reasons (6 months < 2-year waiting period), combines chunks, cites, and refuses when the answer isn't there.

---

## 4. Database

### D13. Schema: insurers → documents → chunks, plus ingestion_runs
- **Denormalised `policy_type` and `access_level` on chunks:** avoids a join on the busiest query (search filters).
- **`file_hash` and `content_hash`:** re-running the pipeline skips unchanged files/chunks (idempotent, saves embedding cost).
- **`embedding_model` column:** tells you which rows to re-embed when switching models.
- **`metadata jsonb`:** new attributes without schema changes.
- **HNSW index (vectors) + GIN index (keywords):** fast meaning search + fast keyword search = hybrid search.
- **CHECK constraints:** the database rejects bad values even if Python has a bug.
- **RLS enabled with no policies:** blocks access through Supabase's public API keys; the backend connects directly.
- **`on delete cascade`** on chunks; **`on delete restrict`** on insurers.

### D14. Python talks to Postgres directly (psycopg 3 + connection pool)
- **Rejected:** `supabase-py` client for data access (it goes through Supabase's REST API).
- **Why:** Direct driver supports pgvector, transactions and pooling.
- **Rules:** parameterised queries (`%s`), never f-strings in SQL (prevents SQL injection); `with` block commits on success, rolls back on error; use the **Session pooler** connection string.

### D15. Schema changes as numbered SQL migration files in Git
- `db/migrations/001_init.sql`, `002_...sql`. The same files run on every environment.

### D16. Environments: local Docker Postgres for dev, Supabase for UAT/demo
- **Rejected:** Supabase branching (not included in the free plan).
- **Why:** Free, and mirrors enterprise dev/UAT/prod with separate `.env` files and the same migrations.

---

## 5. Data

### D17. 30 public documents, 1,019 pages
- Health (Star, HDFC ERGO, Care, Arogya Sanjeevani from ~10 insurers), term life (HDFC Life, LIC), motor (ICICI Lombard), regulator (IRDAI master circular, a scanned PDF for OCR testing).
- **Why multiple Arogya Sanjeevani versions:** near-identical wordings from different insurers test whether retrieval picks the *right insurer*, using metadata filters.
- **Rule:** public documents only. Never employer or client data. PDFs are git-ignored.

### D18. Metadata comes from the source system, not generated by an LLM
- **Rejected:** LLM extraction of metadata from page 1.
- **Why:** Documents arrive with known properties, as in Content Navigator. Every chunk inherits its document's metadata, used to filter and cite at retrieval. (LLM extraction is only for cleaning up old, unlabelled archives.)

### D19. Files in Supabase Storage + metadata in the `documents` table (no CSV at runtime)
- **Rejected:** reading `manifest.csv` from the laptop every run.
- **Why:** Matches enterprise document management (FileNet, S3 + catalog): files in object storage, properties in a database. The pipeline picks up documents with `status = 'pending'`.
- **`manifest.csv`:** used once to load the first 30 documents (a one-time migration). New documents come in later through an upload API.
- **Interview:** "Documents live in object storage with metadata in a registry table. An ingestion worker picks up pending documents, indexes them and updates their status."

---

## 6. Parsing, cleaning and chunking

### D24. Parsing: pypdf for text pages, Docling only for scanned pages (OCR)
- **Test:** Star Comprehensive wording (14 pages, two-column layout).
- **Docling result:** AI layout model read page 1 in the wrong order ("Day Care Centre" definition split, footers treated as sections). Very slow (20+ min for one scanned PDF on CPU).
- **pypdf result:** reads the order stored inside the PDF, which was correct here. Proved by rendering page 1 as an image and comparing. Fast.
- **Decision:** route by page type: text pages → pypdf; scanned pages (no text layer) → Docling OCR (worked on the IRDAI circular).
- **pypdf limits:** no OCR, reads tables as plain lines (see D36).
- **Interview:** "I didn't trust the tool's feature list. I verified the output against the rendered page, found the AI parser misordered two-column text, and routed text pages to a simpler, faster parser."

### D25. Cleaning is a separate step between parsing and chunking
- **Why separate:** the parser should only read; cleaning rules change per insurer; a separate step can be tested on its own (`star_cleaned.txt` with a REMOVED report).
- **What it does:** Unicode NFKC (the ligature "ﬁ" → "fi"); private-use symbols and "ü" bullets → "- "; repeated header/footer lines removed (lines on ≥30% of pages, digits masked so "Page 3" = "Page 4"); per-insurer boilerplate patterns (registered office, UIN line); continuation lines of a removed footer.
- **Bug found and fixed:** v1 removed lone numbers like "50", "250" (table values) as footers. Fix: a footer must be ≥15 characters with ≥5 letters.
- **Rule:** never delete content to make output look clean. Every removed line is listed and checked.

### D26. Chunking strategy: structure-aware (document-based) — replaces D20
- **How:** detect main headings → section label; split into blocks of one complete idea (one definition / one numbered clause / one ombudsman city); pack small blocks of the same section up to the size limit; cut a long block only at safe places (before a list item, a table row, or after a full stop); later pieces get a "[continued] <clause title>" line.
- **Why:** policy wordings are already structured as definitions, clauses, exclusions and conditions. Each clause is one rule; cutting along the structure keeps every rule whole and labelled.
- **Rejected:**
  - Fixed-size: cuts mid-sentence; a half exclusion can give a wrong answer.
  - Recursive character splitting (+ overlap): 2nd choice; good for documents without headings (circulars, brochures, FAQs). Our chunker already uses this idea inside long clauses.
  - Semantic chunking: legal text stays on one topic, so meaning-based cuts are unpredictable; slower; depends on the model.
  - LLM/agentic chunking: costly and not repeatable.
  - Overlap: replaced by the "[continued] title" line (gives context without repeating text).
- **Production idea:** route by document type (structure-based for wordings, recursive + overlap for unstructured docs), and choose using evaluation numbers.
- **Interview:** "I chose structure-aware chunking because policy wordings are organised into clauses; each chunk is one complete rule with its section. I'd pick between strategies using retrieval hit rate on a golden question set."

### D27. Special chunking rules found while testing the Star PDF
- A repeated lower "Section 5 Hospital Cash" line is a **table title**, not a new section → label reverts at the next page.
- A page starting with a lowercase line joins the unfinished clause from the previous page.
- A numbered line after a line ending with ":" stays in the same block.
- Table row = line starting with an amount/number followed by another number or capital word ("5,00,000/- 1,25,000/-", "1 BABY CHARGES"), **not** "60 days prior…" (bug fixed).
- When cutting a long clause, prefer a cut just before a top-level item (A., B., 1., 2.) in the second half of the piece, so "D. Road ambulance" stays with its sub-items.

### D28. Chunk size limit: 1,500 characters AND 450 tokens
- **Problem found:** bge reads at most 512 tokens and silently ignores the rest. Two chunks were 612 and 523 tokens (number-heavy tables use many tokens per character).
- **Fix:** the chunker measures tokens with bge's own tokenizer; limit 450 leaves room for the "policy | section" header.
- **Result (Star PDF):** 107 chunks, max 412 tokens, 0 missing lines.
- **Note:** the warning "516 > 512" during chunking is harmless: it is the chunker testing a candidate that it then rejects.

---

## 7. Embedding and storage

### D29. Contextual header added before embedding
- Text embedded = "<document title> | <section>" + chunk text. The stored `content` is the chunk text without the header.
- **Why:** the vector also carries which policy and which section the chunk belongs to. Free and simple.
- bge needs the prefix "Represent this sentence for searching relevant passages: " in front of **questions only**. Vectors are normalised, so cosine similarity = dot product.

### D30. Advanced embedding techniques postponed (until evaluation shows a need)
| Technique | Why not now |
|---|---|
| Bigger model (bge-base 768) | ~3x slower on CPU; column is vector(384) → schema change + re-embed |
| Long-input model (bge-m3) | Large and slow; token-aware chunking solved the 512 problem for free |
| LLM-generated questions per chunk | One LLM call per chunk (~7,000 for 30 PDFs) → free-tier limits |
| Contextual retrieval (LLM summary per chunk) | Same cost problem; our simple header gives most of the benefit |
| Fine-tuning the embedder | Needs hundreds of labelled pairs + GPU |
| Sparse embeddings (SPLADE) | Postgres full-text search does the keyword job for free |
| HyDE | Extra LLM call on every question → slower answers |
- **Rule:** fix the cheapest cause first, measure, then add complexity.

### D31. Storing chunks: one transaction per document, safe to re-run
- `store.py → save_chunks()`: delete the document's old chunks → insert all new chunks → set document `status = 'indexed'`, all in **one transaction** (all or nothing; no half-indexed documents).
- Re-running is safe (no duplicates).
- Saved per chunk: content, content_hash (SHA-256), token_count, page_start/end, section_title, element_type ('text'), policy_type and access_level copied from documents (fast filters, no join), embedding, embedding_model, metadata {"parser": "pypdf"}.
- Vector sent as text "[0.01, -0.2, ...]" and cast with `::vector`, so no extra library is needed.
- **Verified in Supabase:** 107 rows, 107 vectors, 384 dimensions, document status 'indexed'.

### D32. Reusable building blocks
- `policypilot/ingest/`: `parse_pdf`, `clean_pages`, `chunk_pages`, `embed_chunks`, `embed_query`, `save_chunks`. Plain functions (normal in Python).
- `pipeline.py` (next) will call the same functions in a loop over pending documents. `learn/*_test.py` scripts are only for inspecting each step.

---

## 8. Retrieval

### D33. Hybrid search = vector search + keyword search, merged with RRF
- **Evidence (4 test questions, vector only):** 2/4 correct. "Cataract" failed (vector search found dental/eye chunks), "pre-existing" returned the buy-back clause (12 months) instead of the standard one (36 months).
- **Why:** vector search captures overall meaning but loses single exact words; keyword search finds exact words but not meaning. Each covers the other's blind spot.
- **RRF (Reciprocal Rank Fusion):** each list gives a chunk 1 / (60 + rank); scores are added. Uses only positions, because the two score scales are not comparable.
- **Result:** all 4 correct chunks now in the top 5 (cataract chunk 62 at #1).

### D34. Keyword scoring: BM25-style rare-word weights (not plain Postgres ranking)
- **Problem:** Postgres `ts_rank` scores all words equally, and AND-matching of a whole question finds nothing. Common words ("treatment", "year") buried "cataract".
- **Fix:** OR-match the question's words; weight of a word = ln((N - df + 0.5) / (df + 0.5)) (N = all chunks, df = chunks containing the word). Rare words count a lot, common words almost zero.
- **Result:** cataract chunks moved to keyword #1 and #2.
- **Note:** this is the IDF part of BM25 (no term-frequency or length normalisation). Full BM25 would need an extension, e.g. ParadeDB pg_search.

### D35. Next retrieval steps (planned)
- **Reranker** (`BAAI/bge-reranker-base`, free, local, cross-encoder): re-scores the top 20 by reading question + chunk together. Fixes wrong order (buy-back above standard).
- **Neighbour expansion:** when a chunk starts with "[continued]", also fetch the chunk before it (cataract list in chunk 62, "24 months" rule in chunk 61).
- **Later options:** metadata filters (insurer, section type), parent–child retrieval, query rewriting, score threshold.

### D37. Reranker: `BAAI/bge-reranker-base` (cross-encoder), top 20 → best 5
- **How:** reads question + chunk together and scores how well the chunk answers it. The chunk is sent with its section title, so "Section 12 Optional Cover" vs "STANDARD EXCLUSIONS" is visible to the model.
- **Why only 20:** a cross-encoder is precise but slow (one model run per question–chunk pair), so it re-orders a short list found by the fast hybrid search ("retrieve wide, rerank narrow").
- **Rejected:** `cross-encoder/ms-marco-MiniLM-L-6-v2` (much smaller and faster, but weaker); paid rerank APIs (Cohere, Voyage).
- **Cost:** ~1 GB one-time download; a few seconds per question on CPU (to be measured).
- **Code:** `retrieve()` = hybrid_search (20) → rerank (5).
- **First result (14 Dec, 4 questions):** cataract ✅ (62 #1, the "24 months" chunk 61 also in top 5); grace ✅; pre-existing not fixed (definition #1, buy-back #2, standard #3, scores 0.96/0.95/0.93, almost equal); air ambulance worse (chunk 19 dropped to #2, all scores near 0, possible truncation of the end of the chunk). **~20 s per question on CPU**, which is too slow for a chat app. 
- **Decision (14 Dec):** reranker kept in the code but **OFF by default** (`retrieve(..., use_reranker=False)`). Reasons: ~20 s per question on CPU, and no clear quality gain (1 better, 1 worse, 2 unchanged on 4 questions). Hybrid search alone already puts the right chunk in the top 5 for 4/4. Re-test with the golden set: hybrid only vs bge-reranker-base vs ms-marco-MiniLM-L-6. Pre-existing (standard vs buy-back): handled in the LLM prompt by mentioning optional covers separately, because both chunks are needed for a complete answer.
- **Interview:** "I added a cross-encoder reranker, measured it, and found it cost 20 s per query on CPU with no clear gain on my test set, so I made it a switch that is off by default and will decide with evaluation numbers. In production it would run on a GPU or a rerank API."

### D38. Neighbour expansion: a "[continued]" chunk brings the start of its clause
- **Problem:** long clauses are split; the list sits in a "[continued]" chunk while the main rule ("excluded for 24 months") is in the chunk where the clause starts. Cataract: list in chunk 62, rule in chunk 61.
- **Rule:** for every retrieved chunk that starts with "[continued]", also fetch the nearest earlier chunk of the same document that is NOT "[continued]" (the clause start), and place it just before. No duplicates. Two steps deep works too (63 → 61).
- **Why this rule and not "always fetch ±1 chunk":** ±1 adds unrelated neighbours to every result (more tokens, more noise for the LLM). Our "[continued]" marker tells us exactly when a chunk is incomplete, so we fetch only then.
- **On by default** (`retrieve(..., use_neighbours=True)`); a result can have a few more than top_n chunks.
- **Related idea:** parent–child retrieval (search small chunks, send the whole section). Our rule is a light version of it.

### D39. Answer step: LangGraph graph retrieve → generate (or not_found), Gemini with numbered sources
- **Graph:** START → `retrieve` (hybrid search + neighbour expansion, adds document titles) → conditional edge: chunks found → `generate`, none → `not_found` → END. File: `policypilot/graph/answer_graph.py`, entry point `ask(question)`.
- **Prompt rules:** use only the numbered sources; if not there, reply exactly "I couldn't find this in the policy documents."; cite [n] after every fact; copy numbers exactly; standard rule first, optional cover/buy-back separately; 2–5 plain sentences. Temperature 0 (same question → same style of answer).
- **Citations built by code, not by the LLM:** the code reads the [n] numbers in the answer and builds the Sources list (document, pages, section, chunk) from the retrieved chunks. A number that wasn't retrieved (e.g. [99]) is ignored, so a citation can never point to a page we didn't give the model.
- **Each source is labelled** "[n] document | pages | section" so the LLM sees whether a rule is from "Section 12 Optional Cover" or "STANDARD EXCLUSIONS".
- **Honest note:** retrieval almost always returns 5 chunks (top-k always returns k), so `not_found` rarely fires; the real "out of scope" guard is prompt rule 2. Tested with "What is the premium for a 35 year old?" (not in the wording).
- **First real result (15 Dec, Star PDF): 5/5 correct.** Pre-existing: 36 months standard + 12 months only with the optional buy-back (exactly the ideal answer). Cataract: 24 months, not covered in year 1. Grace: 15 days (monthly). Air ambulance: Rs.2,50,000 per hospitalization, Rs.5,00,000 per policy period. Premium for a 35-year-old: "I couldn't find this in the policy documents." ~2 s per answer (first call ~9 s).
- **Bug found and fixed:** Gemini sometimes cites as "[1, 2]"; the first regex only read "[2]", so two answers showed no Sources. Now every number inside square brackets is read.
- **Model:** `gemini-3.5-flash-lite` via Google's own `google-genai` library (already installed; `langchain-google-genai` could not be installed in my venv, "from versions: none"), key from `.env` (GEMINI_API_KEY). LangGraph does the flow; the Gemini SDK is called inside the node. Groq fallback comes later.

### D40. pipeline.py: index every pending document from the bucket, one at a time, never stop on one failure
- **Flow per document:** status 'processing' → download from Storage (S3 API) → SHA-256 must equal `documents.file_hash` → parse (pypdf) → scanned check → clean → chunk (token-aware) → embed → `save_chunks` (one transaction, status 'indexed').
- **Scanned PDFs skipped for now:** if more than half the pages have < 50 characters of text, mark `failed` with "needs_ocr: …" and continue. OCR (Docling) becomes a separate, slower step later.
- **Errors:** any error marks that document `failed` with the error message, and the loop goes on to the next document.
- **Audit:** every run is a row in `ingestion_runs` (seen, indexed, skipped, chunks, failures).
- **Safe re-runs:** only `pending` documents are picked; re-indexing replaces a document's chunks (no duplicates). To retry a failed document, set its status back to 'pending'.
- **`--limit N`:** run a few documents first before the whole set.
- **Tested locally:** good PDF ✅ indexed; scanned ✅ skipped; hash mismatch ✅ failed; missing in bucket ✅ failed; run log ✅.
- **Known risk:** cleaner and chunker were tuned on the Star PDF. Other insurers' layouts may give weaker chunks (empty section labels, leftover footers). Check per-document quality after the first run.

### D41. First full run (15 Dec): 26 indexed, 2 failed (NUL bytes) → cleaner now removes control characters
- **Runs:** `--limit 3` (3 indexed, 268 chunks) + full run (23 indexed, 2 failed, 2,210 chunks), plus Star wording indexed earlier.
- **Failure:** `icici_lombard_bundled_private_car_wording.pdf` and `icici_lombard_private_car_wording.pdf`: "PostgreSQL text fields cannot contain NUL (0x00) bytes". pypdf extracted invisible NUL characters from those PDFs.
- **Fix:** `cleaner.normalize()` removes control characters (\x00–\x08, \x0b, \x0c, \x0e–\x1f, \x7f), keeping tab and new line. Star output verified unchanged. Retry = set the 2 documents back to 'pending' and run the pipeline again. **Re-run result: both indexed** (44 pages → 198 chunks; 47 pages → 224 chunks), 0 failed.
- **Good sign:** the failed documents left no half-saved chunks (save_chunks is one transaction), and the run continued with the next document.
- **Lesson:** real-world PDFs contain hidden bytes; sanitise text before the database. Interview: "My first full run failed on 2 of 30 PDFs because of NUL bytes. The pipeline isolated the failures, logged them, and I fixed it in the cleaner and re-ran only those two."
- **To check:** one of the 30 documents does not appear in either run (probably the scanned IRDAI circular, status not 'pending'); `lic_tech_term_brochure.pdf` gives 21 chunks from 2 pages (very fragmented?); a 472-token chunk in Care Supreme (above our 450 limit, below the model's 512).

### D42. Corpus check after the full run (15 Dec): stored correctly, but section labels missing for most insurers
- **Totals:** 29 documents, 3,007 chunks, 3,007 with vectors, all 384 dims, max 472 tokens. Every document has chunks up to its last page.
- **30th file:** `icici_lombard_private_car_3yr_wording.pdf` is in the bucket but has no documents row: the seed skipped it because its SHA-256 equals another file's (duplicate content, dedup by file_hash worked as designed). To confirm with Get-FileHash.
- **Main finding:** section detection was written for the Star layout. 22 of 29 documents have NO section label on any chunk (`section_title = ''`), e.g. all ICICI wordings, HDFC ERGO, Care, all Arogya Sanjeevani wordings, the IRDAI circular. Only the Star documents (and partly Go Digit, HDFC Life bond, Star Health Assure) have labels.
- **Impact:** chunks still start at numbered clauses and nothing is lost, but: weaker contextual header for embeddings, no section text for keyword search, the LLM can't see "optional cover" vs "standard", citations show pages only.
- **Other:** `lic_tech_term_brochure.pdf` 2 pages → 21 chunks (10.5/page, to inspect); Care Supreme has one 472-token chunk (above our 450, below the model's 512).
- **Plan:** (1) test answers on non-Star documents to measure the real impact; (2) insurer/document filter (many insurers now); (3) generic heading detection, most likely using font size/bold from the PDF (pdfplumber) instead of Star-specific text patterns.

### D43. Document filter: detect insurer + product in the question, search only those documents
- **Baseline (12 questions, 10 insurers, no filter):** top-1 from the right document 10/12, chunks from the right document 36/60 (60%). Many "passes" were the cover page (chunk 0, page 1), ranked first only because it contains the insurer and product name; the answer chunks were shared with look-alike documents (9 Arogya Sanjeevani wordings, 9 ICICI motor wordings). Goods-vehicle question: 0/5 (all from private-car wordings).
- **Root cause:** insurer/product names were treated as ordinary search words instead of "search only this document".
- **Fix (`policypilot/retrieval/doc_filter.py`), rules not an LLM:**
  1. Insurer: whole-word match of known names per insurer (`INSURER_ALIASES`). Everyday words are not used alone ("care", "national"). A short name shared by two insurers ("hdfc") counts only if no specific name ("hdfc ergo", "click 2 protect") is present.
  2. Product, per insurer: keep the documents whose title shares the most product words with the question (title words minus generic words like policy/wording/prospectus and minus the insurer's own name). No product word → all of that insurer's documents.
  3. No insurer named → no filter (search all).
- **Tested on 20 questions incl. tricky ones:** "day care" ≠ Care Health; "licence" ≠ LIC; "HDFC" alone → both HDFC insurers; "Compare Star and Care Supreme" → Star docs + Care Supreme; "IFFCO Tokio Arogya Sanjeevani" → normal + micro.
- **In search:** `retrieve(..., use_doc_filter=True)` (default) adds `document_id = any(...)` to both vector and keyword SQL. Keyword rare-word weights are still counted over all chunks.
- **Why rules:** fast, free, explainable, testable. **Next level:** store aliases in the insurers table; use an LLM to extract insurer/product only when the rules find nothing; or let the user pick the policy in the UI (most reliable).
- **Limit:** a question that names no insurer still searches everything (e.g. "cataract limit in Arogya Sanjeevani" mixes 9 insurers): the answer should then say which insurer each fact comes from.

### D44. Filter result + remove insurer/product names from the search text
- **With the filter (15 Dec):** top-1 from the right document 12/12 (was 10/12); chunks from the right document 60/60 = 100% (was 60%).
- **Remaining problem:** the cover page (chunk 0, page 1) was still #1 in 5 of 12 questions, because it contains the insurer and product name. It wastes one of the 5 slots.
- **Fix:** once the filter has chosen the documents, the insurer and product words carry no information inside them (every chunk is about that product), so they are removed from the text used for searching: "What is the cataract limit in ICICI Lombard Arogya Sanjeevani policy?" → search "What is the cataract limit in policy?". The original question still goes to the LLM.
- **Safety:** if no topic word is left ("Tell me about ICICI Lombard Arogya Sanjeevani"), search with the full question.
- **What the document test does NOT prove:** right chunk (context recall), answer only from context (faithfulness), correct answer (answer correctness). Those need the golden set with expected answers taken from the PDFs, then RAGAS.

### D45. Golden set v1: 43 questions with answers taken from the PDFs, and an evaluation script
- **Built from the PDFs themselves** (all 30 staged and read with pypdf), not from memory: each question has the expected document(s), page(s), a short expected answer, key facts that must appear (e.g. "36 months"), and a short source quote. **Every key fact was checked automatically on its expected page: 43/43 found.**
- **Mix:** 36 plain-text clauses, 3 table facts (hospital cash, premium chart, age table), 1 clause that crosses a page break (Universal Sompo cataract, p10→11), 1 question with no insurer named, 2 not in any document (claim settlement ratio of ICICI Lombard / Care Health). Covers 15 insurers incl. IRDAI.
- **Traps included on purpose:** Care Supreme PED is 48 months (others 36); Star Health Assure's 10% co-payment applies only to entry age 61+ (the summary table omits the condition); the Star prospectus contains a premium chart, so "premium for a 35-year-old" is now answerable.
- **Duplicate confirmed:** `icici_lombard_private_car_3yr_wording.pdf` has the same SHA-256 as `icici_lombard_private_car_wording.pdf` → 29 documents is correct.
- **Metrics (`learn/golden_eval.py`):** doc hit@5, page hit@5 (our context-recall measure: did the LLM get the page holding the answer?), rank of the first right page; with `--answers`: correct (all key facts present, or "couldn't find" for not-in-docs), cited (a source points to an expected page). Each run saved as `data/eval/results_<date-time>.csv` to compare runs.
- **RAGAS later:** adds LLM-judged faithfulness and answer relevancy; needs `pip install ragas` (pip problem in the venv) and Gemini quota. Our key-fact checks are deterministic and free, so they come first.

### D46. First golden-set run (16 Dec): doc hit 40/41, page hit 37/41 → 2 fixes, 1 diagnosis
- **Result (retrieval only):** doc hit 40/41 (98%), page hit 37/41 (90%); tables 3/3, cross-page 1/1.
- **Q01 was a golden-set error:** the same standard PED clause is on page 8 of the Star prospectus too, and retrieval found it (rank 2). Lesson: the same answer can be on different pages in different files → expected pages are now stored **per file**; alternative pages added for Q01, Q02, Q03, Q18 (p33 sub-limit table), Q22 (p29). All re-verified on the PDF text: 0 problems.
- **Q35 was a filter bug:** "For how long is own damage covered in the bundled private car policy?" picked the Stand-alone Own Damage wording, because "own damage" matched 4 of its title words vs 3 for "Bundled Private Car". Fix: score = (share of the title's product words found in the question, then count). Bundled 3/3 = 100% beats stand-alone 4/6 = 67%; count breaks ties (Supreme Plus 4 words beats Supreme 3). Digit-only title words ignored. All 43 golden questions now get the right document in the filter.
- **Q34 (overloading) and Q36 (tyres) are real search misses:** "overload" occurs only on page 1 of the goods wording, yet page 1 was not in the top 5. Suspected cause: RRF lets a chunk that is middle-ranked in BOTH lists beat a chunk that is #1 in only ONE list. Not changed yet: `learn/why_missed.py` shows vector and keyword ranks separately to prove the cause first.

### D47. First answer run (16 Dec, before the D46 fixes): real score 39/43, no invented facts
- **Automatic result:** correct 39/43, cited 33/40. **Manual review of all 43 answers** (claims checked in the PDFs): no invented facts; e.g. "no waiting period for subsequent deliveries" (Star Assure p6) and HDFC's optional PED reduction (p15) are real clauses.
- **Checker errors found:** Q17 answered "30-day" (correct) but the checker wanted "30 days" → normaliser now also removes hyphens and plural units (days→day). Q36 passed only because "50%" appeared in a side clause → Q36 now also requires "same time" (the real condition).
- **Real problems (4):** Q34 retrieval miss (answered "couldn't find", which is the safe behaviour); Q35 filter bug (fixed in D46); Q36 answered from side clauses (total-loss special exclusion p11, optional "delete 50% limit" p21) instead of the main rule on p1; Q15 did not say Care's air ambulance is an Optional Benefit, likely because Care chunks have no section label (D42).
- **Golden set:** alternative pages added (Star prospectus p1 for air ambulance, p3 for bariatric). Re-verified: 0 problems.
- **Lesson:** automatic key-fact checks are cheap and repeatable but can be wrong both ways; a human (or LLM-judge) review of a sample is still needed. That is why RAGAS-style judged metrics come next.

### D48. RRF with reserved slots: the top 2 of each search list always survive the merge
- **Diagnosis (`learn/why_missed.py`, 16 Dec):** Q34 overloading: the right chunk (p1) was **keyword #1** but not in vector top 20; plain RRF ranked it 6th (1/61 = 0.0164) behind chunks that were middle-ranked in BOTH lists (e.g. chunk 39: vector #11 + keyword #2 = 0.0302), so it was dropped from the top 5. Q36 tyres: right chunks keyword #2/#3, not in vector top 20, dropped the same way. A replay with the exact ranks reproduced the laptop's hybrid top 5.
- **Why vector search missed:** the exclusion sentence sits inside a long "The Company will indemnify…" coverage chunk without a section label; its overall meaning is "coverage", not "overloading".
- **Fix:** `rrf_merge(..., reserve=2)`: the top 2 chunks of the vector list AND of the keyword list are always kept; RRF fills the remaining slots and orders the final list. Replay: right chunk kept for Q34 and Q36.
- **Rejected:** higher keyword weight or smaller RRF k (replayed: still loses to "both lists" chunks); more chunks (top 8) costs more tokens and dilutes the context.
- **Trade-off:** a keyword-#1 or vector-#1 chunk is now always shown to the LLM even if it is a side clause (Q36: the p11 special exclusion); the prompt must handle mixed context. Verified by re-running the full golden set (no regressions allowed).
- **Interview line:** "Hybrid fusion can erase a decisive exact-match hit. I diagnosed it per retriever, replayed the fusion with the real ranks, and added reserved slots so each retriever's top results always reach the LLM."

### D49. Golden-set run after reserved slots (16 Dec): retrieval 41/41, real answers ~41/43
- **Automatic:** doc hit 41/41, page hit 41/41 (was 37/41), correct 42/43 (was 39/43), cited 34/40. No regressions: every question that passed before still passes. Q34 overloading and Q35 bundled now answered correctly.
- **Manual review:** Q36 still wrong: it answered from side clauses (IMT special exclusion p11, an optional cover p12) even though the main rule (p1) was now in the context. Q15 passed the checker but is misleading: it calls Care's air ambulance a "standard cover" and then "if taken as an optional benefit"; the PDF (p8) lists it under "Optional Benefits". So real correct ≈ 41/43 (95%). No invented facts: new claims checked (Star Assure delivery waiting p12, HDFC "optional covers" p9, Star prospectus co-payment p12).
- **Cited 34/40 is partly the golden set:** valid alternative pages added for Q05 (Star prospectus p12) and Q10 (Star Assure p12); Q04/Q06 pages were added in D47. Q01 cites the buy-back page (p7, which also states "from 36 months"), a weak but true citation.
- **Root cause of the remaining 2 answer errors:** the LLM cannot tell the main cover from endorsements (IMT clauses), add-ons and optional benefits, because 22 of 29 documents have no section labels (D42). Next fix: generic section detection, then a prompt rule to prefer the main policy wording and to label optional/add-on clauses.

### D50. Generic section detection: bold headings + numbered ALL-CAPS lines, as a heading path
- **Problem (D42, D49):** 22 of 29 documents had no section labels, so the LLM could not tell the main cover from optional benefits and endorsements (Q15 Care air ambulance called "standard", Q36 answered from IMT side clauses).
- **How (no new library):** the parser asks pypdf for each text piece's font; a line is "bold" when its whole text sits in a font named Bold/Black/Heavy/Semibold/Demi. The page text itself is unchanged (verified identical).
- **Heading rule (strict, to reject table headers and address labels):** a bold line (wrapped lines joined) is a heading only if it is numbered ("9.3.", "3.2.14", "21. IMT"), ALL CAPS, or starts with SECTION/Part/Chapter/Annexure + a number or letter; 6–140 characters, ≥2 words, ≤30% digits, no address/phone/%/Rs words. A numbered ALL-CAPS line is a heading even when not bold ("3. DEFINITIONS" in ICICI Arogya Sanjeevani, whose fonts are all italic).
- **Label = heading path** by level (SECTION/PART = 0, "4." = 1, "3.2." = 2, "3.2.14" = 3): e.g. "3. Benefits… > 3.2. Optional Benefits > 3.2.14 Air Ambulance cover", "SECTION C. WAITING PERIOD AND EXCLUSIONS > 1. Waiting Periods". The heading line stays in the chunk text; a heading is never a chunk alone (joined to the next text).
- **Star documents unchanged:** a document with ≥5 Star-style headings keeps the old rules; Star wording, prospectus and Health Assure output verified identical.
- **Bugs found while testing:** keyword rule matched lowercase "part of …" (now needs "PART/Part" + number); heading-only chunks; SECTION ranked equal to "1." (now above).
- **Result on all 29 PDFs (offline test):** chunks with no section 2,621 → 168 (−94%); chunks 2,987 → 3,333; tiny chunks (<150 chars) 77; missing lines 0.
- **Not solved:** Liberty (unnamed fonts "F1/F2", partly labelled through numbered caps), HDFC Life Click 2 Protect Life brochure (unnumbered headings, still unlabelled); a repeated "POLICY WORDING" title sometimes shows as a sub-heading.
- **Prompt rule 5 updated:** sources from optional covers, add-ons, riders, endorsements ("IMT") apply only if opted; give the main policy rule first; never call an optional benefit standard cover.
- **Needs:** re-index all documents, then re-run the golden set (retrieval must stay 41/41).

### D51. Run after re-indexing with sections (16 Dec): 2 fixed, 3 regressions → 3 fixes
- **Re-index:** 29 documents, 3,357 chunks, 0 failed.
- **Golden set:** doc 41/41, page 39/41 (was 41/41), correct 39/43 (auto), cited 36/40.
- **Improved:** Q15 now says Care's air ambulance is an optional benefit; Q34 names the base cover (SECTION I); Q36 now cites the IMT.23 endorsement correctly (still misses the 50% rule on p1 and calls the p11 IMT special exclusion "base policy" → still wrong).
- **Regressions and causes:**
  - Q20 National co-payment: heading "9.3. Copayment" has one word and was rejected (rule needed 2 words), so the clause was glued to "9.2 Documents" with the wrong label. Fix: a numbered heading may have one word (≥4 letters). Also the question says "co-payment" and the PDF "Copayment" (different lexemes in Postgres): keyword search now also searches the joined form of hyphenated words.
  - Q01 Star PED: "couldn't find" although retrieval was identical to the previous run (Star chunks unchanged) → a generation problem. New prompt rule 5 also leaked its own example into answers (Q14 "described under Section I", but HDFC has no Section I) and added unrequested add-on details (Q34, Q36). Fix: rule 5 rewritten: answer directly with the base-policy rule first; mention optional/endorsement clauses only when they change the answer; no example section name. `learn/ask_repeat.py` checks answer stability (LLMs are not fully repeatable even at temperature 0).
  - Q35 bundled car: the answer chunk (p1, "Section IV (Own Damage) for one year") is correct and labelled, but no longer retrieved. Suspected: many chunks now carry "Own Damage" in their section label (labels are part of the keyword index and of the embedding header), so they compete. To be proven with `why_missed`.
- **Lesson:** a change that helps most documents can hurt individual questions; only a full golden-set run after each change shows it.

### D52. Run after the D51 fixes (16 Dec): retrieval 40/41, answers 41/43 → question-phrase meaning + stricter citations
- **Re-index:** 29 documents, 3,387 chunks. **Golden set:** doc 41/41, page 40/41, correct 41/43 (auto), cited 38/40.
- **Fixed:** Q20 (one-word heading "9.3. Copayment" now its own chunk + "co-payment" matches "Copayment": keyword #2); Q01 stable (correct in 3/3 repeats with `ask_repeat`); Q15 now "the base policy does not cover air ambulance; it is an optional benefit".
- **Q17 flagged but correct ("30-day")**: the user's golden_eval.py was the pre-D47 version → resent.
- **Q35 diagnosis (real PDF, local index):** the question phrase "how long" made "long" a rare keyword: keyword top 3 = Hire Purchase / Hypothecation / Lease clauses ("so long as") — exactly the laptop result. The answer chunk (p1 "Section IV (Own Damage) for one year") was vector #3 and outside keyword top 20. Fix: question phrases are replaced by their meaning before keyword search ("how long" → period duration year years; "how much" → amount limit). Answer chunk → keyword #11 (+ vector #3 → expected in RRF top 5; to confirm).
- **Citations:** in 2 of 3 Q01 runs Gemini wrote no [n] at all → rule 3 now: end every sentence with its source number(s); an answer without source numbers is not allowed.
- **Q36:** checker now passes, but the answer is still partial (it cites the IMT special exclusion as "Section I" and the 50% depreciation, not the p1 rule "only if the vehicle is damaged at the same time, limited to 50%").
- **Known limitation (not changed):** Star prospectus heading "μ Exclusions" (symbol-font bullet) is not a Star heading, and a later "Scenario – 3" box takes over the label, so prospectus p8 exclusions are labelled "Scenario – 2/3". Fixing it means changing the Star rules; left for later because answers are correct.

### D53. Run after D52 (16 Dec): retrieval 41/41, answers 43/43 after a golden-set correction
- **Golden set:** doc 41/41, **page 41/41**, correct 42/43 (auto), cited 38/40.
- **Q35 fixed as predicted:** with "how long" read as period/year, the answer chunk went to hybrid #1 (vector #3 + keyword #11); answer "one year from the risk start date".
- **Q36 — the golden set was wrong, not the system:** three clauses apply. p1 Section I: tyres only if the vehicle is damaged at the same time, limited to 50%. p11 IMT.21 "Applicable to all Commercial Vehicles" (except taxis/two-wheelers for hire): not liable for tyres except total loss — this overrides p1 for a miscellaneous (commercial) vehicle. p12 IMT.23 (optional, extra premium): covered if the vehicle is damaged at the same time. The system answered exactly this; my expected answer only knew p1. Q36 now expects "same time" + "total loss" on pages 1/11/12.
- **Q01 citation:** it cites wording p7 (buy-back clause), which states "from 36 months to 12 months" — a valid source → p7 added. All golden pages re-verified: 0 problems.
- **Human-reviewed result: 43/43 answers correct**, retrieval 41/41, no invented facts.
- **Lesson for interviews:** an evaluation set is itself code that can have bugs; when the system and the golden answer disagree, check the source document before "fixing" the system. Here the domain rule (IMT.21 overrides the base exclusion for commercial vehicles) made the system's answer the better one.

### D54. Step 2: ask back when a product is sold by 2+ insurers and no insurer is named
- **Problem:** "What is the cataract limit in Arogya Sanjeevani?" searched all 29 documents; the top 5 chunks could come from different insurers, and the LLM could blend one insurer's limit into another's answer.
- **Built:** new file `retrieval/clarify.py` + a first graph node `check` → (conditional edge) → `clarify` (ask back, END) or `retrieve` (old path, unchanged). Existing retrieve/generate/not_found nodes untouched.
- **Rule (no LLM):** insurer named → old path. Otherwise a product is "named" when the question has 2+ of a title's product words, or all of them if the title has one ("supreme"). If the named product belongs to 2+ insurers → reply "Which insurer's policy do you mean: …" listing them; no search, no Gemini call (fast and free). The list is also returned in state["clarify"] so the Streamlit screen can show buttons later.
- **General questions with no product** ("What does co-payment mean?") still answer as before.
- **Tests (verified on the user's machine, 16 Dec):** learn/clarify_test.py — 8/8 new cases as expected; **43/43 golden questions take the old path** (proof nothing changed); the example question in the reply is itself accepted.
- **Not built (on purpose): "answer once if all insurers agree."** Checking agreement needs a search per insurer plus a comparison, and a wrong "they are all the same" is worse in insurance than one extra question. Revisit after Langfuse/RAGAS.
- **Interview line:** "Ambiguous queries are detected from metadata before retrieval; the system asks a clarifying question instead of guessing, because a blended answer from two insurers is a confident wrong answer."

### D55. Step 3: Gemini → Groq fallback
- **Why:** the Gemini free tier has daily/minute limits (error 429) and can be down; without a fallback the whole app fails. An enterprise app must not depend on one provider.
- **Built:** new `graph/llm.py` with `call_llm(system, prompt)` → (text, model used). Tries Gemini (30 s timeout); on **any** Gemini error, sends the **same system prompt + sources** to Groq at temperature 0. If both fail → one clear error naming both causes. `generate_node` now calls `call_llm`; the citation code, prompt and other nodes are unchanged. The state gets `llm` = which model answered (useful for Langfuse later and for spotting quality differences).
- **Groq model:** `GROQ_MODEL` in .env, default **`openai/gpt-oss-120b`**. First choice `llama-3.3-70b-versatile` returned 404 model_not_found on the user's key (16 Dec); the key's list had gpt-oss-120b/20b, qwen3.8-27b, allam-2-7b — 120b is the strongest general chat model there. This proved the 'setting, not code' choice right. A setting, not code, because Groq retires models often; learn/llm_test.py prints the models the key can use.
- **pip:** `pip install groq` worked (pip 24.0, Python 3.11 venv) — the earlier "from versions: none" problem did not recur.
- **Not done:** an empty Gemini reply (blocked) still returns "I couldn't find this…" instead of trying Groq (kept the old behaviour); no retry-with-wait on 429 yet.
- **Verified on the user's machine (16 Dec):** Groq direct OK; fake Gemini outage → `groq:openai/gpt-oss-120b`; full cataract question via Groq = "25% of SI or ₹40,000 per eye, whichever is lower" [p11], same facts and same page as Gemini; normal run → Gemini. Fallback answers stay grounded and cited.
- **Tested here** with stand-in clients: Gemini OK → Gemini; Gemini error → Groq; both fail → clear error; graph builds with all 5 nodes.
- **Interview line:** "The LLM call is behind one function with a provider fallback, same prompt and temperature, and the answering model is recorded, so a provider outage degrades gracefully instead of failing."

### D56. Step 4a: FastAPI web API
- **Why:** so any client (Streamlit screen, Postman, another team's system) can use PolicyPilot over HTTP; a UI should never import the pipeline directly — the API is the contract.
- **Built:** `policypilot/api/main.py`. `GET /health`; `POST /ask {"question"}` → `{status: answered|clarify|not_found, answer, sources[], clarify_insurers[], llm, time_ms}`. Auto test page at /docs (Swagger).
- **Choices:** Pydantic validates input (3–500 characters → otherwise 422); graph compiled and embedding model loaded **once at startup** (lifespan), not per question; endpoint is `def` (not `async def`) because the pipeline blocks on DB/model/LLM, so FastAPI runs it in a worker thread; both LLMs down → **503** with the reason; `status` lets the UI decide what to show; `clarify_insurers` lets the UI show buttons.
- **Installed:** fastapi, uvicorn.
- **Tested here** with a stand-in graph: answered / clarify / not_found / 503 / 422 all correct.
- **Verified on the user's machine (16 Dec), learn/api_test.py 4/4:** answered (Gemini, 8.2 s, p11 cited) · clarify (0.3 s, 9 insurer buttons, no LLM) · not_found (2.6 s) · 422 for "hi". Setup lesson: the package `api` folder must sit inside the inner `policypilot\` package folder with `__init__.py`, else `ModuleNotFoundError`. Opening `/` gives `{"detail":"Not Found"}` by design (no root endpoint; use `/docs`).
- **Not yet:** authentication and access levels (step 5), rate limiting, caching (step 7), streaming.

### D57. Step 4b: Streamlit chat screen
- **Built:** `policypilot/ui/app.py`. Chat history, answer, "Sources (n)" expander (document, pages, section, file), model + time caption, example questions, API status in the sidebar, Clear chat.
- **Talks only to the API** (`POST /ask`, URL from env `POLICYPILOT_API`, default 127.0.0.1:8000) — never imports the RAG code, so UI and backend can be deployed separately (and Docker later = two containers).
- **Clarify buttons:** status "clarify" shows one button per insurer under the newest message; a click re-asks "<question> (<insurer>)?". Checked on the real document table: all 9 Arogya Sanjeevani insurers route to exactly that insurer's document, 0 problems.
- **Never crashes:** API down → "Cannot reach the API… is uvicorn running?"; 422 → "3 to 500 characters"; 503 → shown as an error; not_found shown as a warning.
- **Streamlit basics used:** the script re-runs top to bottom on every click, so chat history lives in `st.session_state`; `st.rerun()` redraws after a new answer.
- **Tested here** with Streamlit's AppTest + a stand-in API: ask → clarify buttons → click Go Digit → answer with sources; API down → error message; no exceptions.
- **Not yet:** login/roles (step 5), streaming the answer word by word, feedback buttons (👍/👎 for Langfuse in step 6).

### D58. Pause fixes: user tests the screen first, then all issues fixed in one batch
- **Decision (user, 16 Dec):** test the Streamlit screen thoroughly first, collect every issue, then fix them together, so each fix is designed with the full picture and the golden set is re-run once.
- **Issues found so far (open):**
  1. **Vague "my policy" questions blend products.** "Is engine damage covered in my vehicle policy?" names no insurer or product, so step 2 does not trigger; the top sources came from 4 ICICI products (misc vehicle, goods vehicle, private car CIS, prospectus) and the answer merged them. Planned: post-retrieval check (sources span 2+ products and none named → ask "which policy?" with buttons); full fix = user's own policy as the filter (step 5).
  2. **General concept questions get legal definitions.** "What is a health policy?" → the documents' definition of "Policy" (grounded, but unhelpful), possibly from 2 documents without saying whose. Planned: query router in step 5 (policy question → RAG; concept → labelled general explanation/glossary; out of scope → decline) + prompt rule to name the source document when no insurer is given.
  3. **Natural, messy questions fail.** "so my bike was stoken will it covers the insurance i took it from icici and if i want to take new which one would be better" → "I couldn't find this". Causes: typo ("stoken"), everyday words ("bike" vs "two-wheeler"), two questions in one (theft cover + a recommendation), and no ICICI two-wheeler document is indexed (only car, goods, misc vehicle). Planned: agentic steps — LLM query rewrite, split into sub-questions, route (policy → RAG, "which is better" → decline/compare), and a helpful not-found ("no ICICI two-wheeler policy is indexed").
  4. **Wrong section labels on correct chunks (Aditya Birla Arogya Sanjeevani).** Test "annual cumulative bonus increase and maximum": the answer was correct (5% per claim-free year, renewed without a break, max 50% of SI; p5 + p13). But p5's chunk is labelled "5. Post Hospitalisation" — the heading "II.a Cumulative Bonus (CB)" (roman numeral + letter) is not recognised. And p13 (the summary table at the end) is labelled "26. Terms and conditions > 6.6 Payment of Claim", carried over from the previous section. Effect: misleading source labels in the UI and a wrong section in the embedding header. Planned: recognise roman/letter headings ("II.a", "III.") and reset the label for tables and annexures.

### D59. User's 70-question evaluation dataset + batch runner
- **Dataset (built by the user, 17 Dec):** `PolicyPilot_RAG_Golden_Evaluation_Dataset.xlsx` — 70 questions across all 30 PDFs: 50 positive (should answer, with PDF + page + section locator) and 20 negative (missing schedule data, out of corpus, unrelated topic, cross-insurer/version traps, ambiguity). Scoring guide with 6 metrics (retrieval, faithfulness, completeness, citation, abstention/clarification, cross-document isolation), each 0–2.
- **Dataset verified against the PDF text:** 47/50 positive rows matched automatically; PP-015, PP-016, PP-049 were checked by hand (numbers written as "48 (forty eight) months") — all expected pages correct.
- **Built:** `learn/run_dataset.py` — sends every question to the running API (screen-independent, rerunnable), writes `data/eval/dataset_results_<time>.xlsx` = the user's columns + answer, status, sources (file, page, section), LLM, time, automatic File hit / Page hit (positives) and Behaviour check (negatives: not_found or clarify = OK; "answered" = REVIEW), plus empty columns for the 6 manual scores. `--only PP-001,PP-069` runs a subset.
- **Why a script, not screenshots:** exact text, about 10 minutes instead of an hour, and rerunnable before/after fixes (regression testing). Trust: it runs on the user's machine; every verdict in the review quotes the PDF page so the user can spot-check.
- **Tested here** with a stand-in API: 70 rows, 25 columns, colours, all page formats ("1; 1", "1 (each)", "Not present", "N/A") parsed correctly.

### D60. First run of the 70-question dataset (17 Dec) — reviewed against the PDFs
- **Automatic:** positives file hit 46/50, page hit 40/50; behaviour OK 54/70. All answers by Gemini.
- **Human review (every verdict quotes the PDF page, file dataset_results_20261217_1603_reviewed.xlsx):** positives **42 PASS / 4 PARTIAL / 4 FAIL**; negatives **14 PASS / 5 PARTIAL / 1 FAIL** → **56 PASS, 9 PARTIAL, 5 FAIL of 70**. No invented numbers; 1 misattribution (PP-028). 4 of the 10 "page NO" were valid alternative pages (p19 schedule, p3 table, p1 clause, p3 perils).
- **Issue groups for the batch fix (adds to D58 issues 1–4):**
  - A. **Bug — "not found" with citations:** the model writes "I couldn't find this… [1, 2, …]", the exact-match check fails, so status = answered and irrelevant sources are shown (PP-051, 054, 057, 059, 068). Easy code fix.
  - B. **Retrieval misses:** PP-011 (UIN in a repeated page header, probably removed by the cleaner), PP-020 (SBI CIS p1 "forty-eight 48 months"), PP-040 (bundled p1 "Applicability of coverage"). Diagnose with why_missed.
  - C. **Multi-document / version questions:** PP-039 (compare 2 wordings), PP-059 and PP-070 (v03 bond vs v04 CIS mixed or not flagged) + D58 issue 1. → agentic split + version-aware answers.
  - D. **Policy-schedule questions** ("my room/SI/IDV", exact premium): PP-052, 056, 061 explain the product instead of saying "your value is in your Policy Schedule". → router/prompt rule.
  - E. **Precision/completeness:** PP-028 (misattributed formula), 032 (placeholder not explained), 043/044 (no product code/UIN), 062 (vague "no").
  - F. **Section labels** (D58 issue 4) seen in PP-001, 002, 005, 009, 024.

### D61. External review of D60 ("RAG Evaluation Review & Development Roadmap", 17 Dec) — what we adopt
- **Agree and adopt:** P0 first = version/policy isolation, clean abstention (no citations, correct status), schedule-aware answers; then ingestion/retrieval fixes (UIN + product code as document metadata, PED↔Pre-Existing Disease style synonyms, CIS/first-page tables), placeholder detection, option-bound formulas; expected answers split into required facts vs optional context (PP-001 = PASS); 0–2 scores on 6 dimensions; hard gates: 100% insurer/product/version isolation, no citations on abstentions; save retrieved chunks per test, not only the answer.
- **Already in place (report assumed not):** hybrid vector + BM25-style keyword search with RRF; reranker benchmarked (off: ~20 s/question on CPU, no gain); insurer/product filter before ranking; citations built by code from chunk metadata (the LLM never writes page/section labels — the wrong labels come from the chunker, issue F).
- **Agentic decision:** agree with the decision gate — fix foundations first, re-run, then add **deterministic LangGraph steps** (comparison = retrieve A, retrieve B, compare; version check; clarify) before any free-form agent. Step 2's clarify node is already this style.
- **New to add:** UIN/version/document-type columns on `documents`; response statuses answered / partial / clarify / abstained / out_of_corpus; LLM-judge scoring of the 6 dimensions (step 6, RAGAS) because manual scoring of 70 rows per run is too slow.

### D62. Fix batch 1 (changes 1, 4, 6 of the D61 plan) — no re-indexing needed
- **1. Clean refusals** (`answer_graph.py`): if the answer starts with "I couldn't find this…" (straight or curly apostrophe), return exactly NOT_FOUND with **no sources**, so the API status becomes not_found. Prompt rule 2 now also says "no source numbers". Targets PP-051, 054, 057, 059, 068.
- **4. Synonyms** (`retriever.py`, keyword search only): PED, IDV, NCB, CIS, ROP, GSV, UIN, TPA, ICU (any case) and OD, TP, SI, PA, CB (CAPITALS only, so "od"/"pa" in normal text are untouched) add their full form; a full form adds its 3-letter short form. Tested: "PED waiting period" → National p6 "6.1 Pre-Existing Diseases" is keyword #1. Touches golden Q01/Q12/Q16/Q24 (adds "ped") and 22 dataset questions → both sets must be re-run. Target PP-020.
- **6. Prompt rules 7–12:** own values only in the Policy Schedule ("my/actual/exact/selected" → say so first, then general options); placeholders like "<<>>" are blanks, never values; yes/no questions start with Yes/No/"The documents do not say"; formulas and limits stay with their own option/plan; facts from different documents/versions are named, not merged; product identity includes code + UIN. Targets PP-028, 032, 043, 044, 052, 056, 061, 062 (and helps 059, 070 until the version check exists).
- **Diagnostics:** the API now returns `retrieved` (all chunks given to the LLM); run_dataset.py saves them in a new column, so each miss can be traced to retrieval vs answer.
- **Tested here:** refusal cleanup (3 cases), synonyms (6 phrasings + local keyword search), API `retrieved` field. Real check = user re-runs golden 43 + dataset 70.

### D63. Run after D62 (17 Dec 17:11) and fix batch 1b — two prompt rules had side effects
- **Run:** file hit 47/50, page hit 39/50, behaviour OK 55/70 (1 answer via Groq). Reviewed: **58 PASS / 8 PARTIAL / 4 FAIL** (was 56/9/5).
- **Fixed by D62:** PP-032 (placeholder explained), 043 (product code 3003 + UIN), 052/056/061 (lead with "your value is in your Policy Schedule"), 062 (clear "No"), 054/057/068 (clean refusal, status not_found). PP-011 half-fixed (gives the Micro UIN; the regular wording was not retrieved — needs the comparison step).
- **Side effects (my rules):** rule 9 ("The documents do not say") became a new refusal phrase with citations that the cleanup missed (PP-059, 065); rule 7 over-triggered — "your values are in your Policy Schedule" for a resale value (063) and a premium quote (051), garbled 058, and a needless sentence in 027. Page hit 40→39 = different valid pages on correct answers (005, 006, 028), not a loss.
- **Batch 1b:** rule 7 now applies **only** to the person's own policy values and says values in no policy document (quote, resale value, claim/complaint status) → plain refusal; rule 9 = Yes/No only when the sources answer, otherwise refusal. `is_refusal()`: starts with a refusal phrase ("I couldn't find this", "The documents do not say/contain", "These documents do not contain", "The sources do not…") **and** is one sentence → exact NOT_FOUND, no sources; longer partial answers are kept.
- **Lesson for interviews:** every prompt rule needs a regression run — a rule written to fix 2 questions changed 6 others. That is why the evaluation set is run in full after every change.
- **Still open for batch 2:** PP-020 (retrieval found the PED clause on wording p14, but the model refused because the question names the CIS), 028 (formula still attributed to the wrong option), 039, 040, 070, 011.

### D64. Run after batch 1b (17 Dec 17:32 dataset, 17:38 golden) — and the new working cycle
- **Dataset 70:** file hit 46/50, page hit 40/50, behaviour OK 56/70. Reviewed: **62 PASS / 3 PARTIAL / 5 FAIL** (was 58/8/4, first run 56/9/5).
  - Fixed by 1b: PP-051, 063, 065 (clean refusals, no wrong "Policy Schedule" line), 058 (placeholder + schedule explained correctly), 027 (no needless sentence), 028 (wrong 110% formula gone), 059 refusal now clean.
  - PP-053 and 057 now answer "No, …" correctly (the documents do answer them) — behaviour check flags them only because status is "answered".
  - **Regression:** PP-011 went from half answer to "couldn't find" (only the Micro document is chosen; the regular wording is never searched).
  - Still FAIL: 011, 020, 039, 040, 070. PARTIAL: 044 (no code/UIN), 059 (no version mismatch named), 064 (odd IMT 30 remark).
- **Golden 43:** 41/41 page, 43/43 correct, 40/40 cited — no regressions; Q32 no longer contradicts itself.
- **Working cycle (user, 17 Dec):** one batch → user runs every test → sends all results → review → next batch. No extra fixes in between.
- **Batch 2 step 1 = diagnosis only:** `learn/why_missed.py` now accepts dataset IDs (PP-…), prints which documents the filter chose, and lists the chunks on the expected page (is the text indexed at all?). Tested locally on PP-040: the "Applicability of coverage" text is indexed on p1 (chunks 0–1) but does not reach the top 5 — "durations" is not a word the clause uses.

### D65. Batch 2 — diagnosis (why_missed on PP-011/020/039/040/070) and fixes (no re-indexing)
- **Diagnosis:** 011 and 039 — the filter chose ONE document (best product-word score per insurer: Micro only; Stand-Alone OD only), the other side was never searched; the UIN text is indexed (chunk 0). 020 — retrieval found the right fact (SBI p14 6.1 PED, 48 months) but the model refused because the question names the Customer Information Sheet. 040 — the "Applicability of coverage" lines sit at the end of a long preamble chunk on p1; neither search ranks it (a "duration → period/year" synonym was tested locally and did NOT help) → moved to the re-index batch with section labels. 070 — retrieval fine (CIS "10. Waiting period" #1); the model mixed v04 CIS and v03 bond because versions were invisible.
- **A. Document identity:** `documents.uin` + `documents.product_code` (migration 003). `ingest/identity.py` finds them by the SHAPE of the number (health ADIHLIP20170V011920, motor IRDAN115RP0013V01200203, life 101N189V04; riders "B" skipped; most frequent wins), because labels are broken in some PDFs ("UIN: my: Optima Secure - …", "Produce Code: 3003"). The pipeline saves it from the RAW text for new documents; the backfill reads the original PDFs in data/raw — the stored chunks are NOT enough: the cleaner removed the UIN header/footer for National and Star (checked locally). Tested on all 29 PDFs: 29/29 UINs correct, IRDAI circular none; codes 3001, 3001/A, 3001/O, 3003, 3008.
- **B. Comparison mode:** `doc_filter` — words same/identical/similar/differ*/compar*/versus/vs/both/between → keep every document whose product words are all in the question, the top-matching 2 (more only on a tie, so subset titles like "Click 2 Protect Supreme" are left out). `retriever.compare_search` — one hybrid search per document (top 3 each) + each document's first 2 chunks (title, UIN, scope). Checked against the real document list: triggers on exactly PP-011 (regular + Micro), PP-039 (Liability Only + Stand-Alone OD), PP-059 (bond v03 + CIS v04); none of the 43 golden questions.
- **C. Answer step:** each source header shows "(UIN …, product code …)"; sources/API return `uin`. Prompt rule 11 now uses the UINs (different UINs = different versions → name each, never merge); rule 13: a question naming one part (CIS, prospectus, brochure, bond, wording) gets the answer from another part of the same product, saying which part/page; rule 14: comparisons describe each document with its UIN, then the difference.
- **Targets:** 011, 039 (comparison), 020 (rule 13), 044 (product code 3008 visible), 059 and 070 (versions visible). 040 → re-index batch.

### D66. Run after batch 2 (17 Dec 20:27 dataset, 20:37 golden)
- **Setup lesson:** the first quick check failed with error 500 `column "uin" does not exist` — the migration had not been run in Supabase. Code that reads a new column must ship with its migration step done first.
- **UIN backfill (user's DB):** 29/29 documents from the original PDFs, identical to the local test.
- **Dataset 70:** file hit 47/50, page hit 41/50, behaviour OK 58/70; 62 Gemini + 7 Groq answers. Reviewed: **65 PASS / 2 PARTIAL / 3 FAIL** (was 62/3/5).
  - Fixed: **PP-011** ("No, different UINs", both UINs from both documents), **044** (code 3008 + UIN), **059** ("No — different versions: bond 101N189V03, CIS 101N189V04"). 053/057 now clean refusals.
  - PARTIAL: 070 (facts kept apart per document, but versions not named), 064 (odd IMT 30 remark).
  - FAIL: **020** (rule 13 did not help — the model still refuses; the CIS page itself is not retrieved), **039** (both documents now retrieved, but the model refuses because no chunk states "the difference"), **040** (needs re-chunking).
- **Golden 43:** page 41/41, correct 42/43, cited **35/40** (was 40/40).
  - Cited drop = **Groq's citation format**: gpt-oss writes 【1】 or 【1†L5-L9】, which our citation parser does not read (Q07, Q20, Q28, Q32, Q34 — all Groq). Groq answered because Gemini's free per-minute limit was hit after a day of runs.
  - Q36 incorrect: the answer starts "Yes, covered…" and omits the IMT.21 total-loss exclusion (p11). Rule 9 (start with Yes/No) pushes a yes/no on a conditional answer.

### D67. Batch 3 — Groq citations, conditional yes/no, comparisons, named CIS part, pacing (no re-indexing)
- **1. Groq citation format** (`answer_graph.py`): gpt-oss writes 【1】 / 【1†L5-L9】; they are rewritten to [1] before citations are parsed. Tested on the 5 real Groq golden answers (Q07, Q20, Q28, Q32, Q34): all now give sources. Expected golden cited back to 40/40.
- **2. Rule 9:** "Yes"/"No" only for an unconditional answer; otherwise start with "Only if…" / "It depends:" and list every condition and exception (e.g. a total-loss rule). Targets Q36, PP-064, PP-070.
- **3. Rule 14:** for comparisons, describing what each document covers IS the answer — do not refuse because no single chunk states the difference. Target PP-039.
- **4. Named part** (`retriever.py`): a question naming the "Customer Information Sheet"/"CIS" also gets the best 2 keyword chunks from the CIS pages of the chosen documents (pages of chunks mentioning "Customer Information Sheet", plus the next page) — the CIS is often a few pages inside the wording (SBI p1–2, ICICI Annexure B). Tested locally: bundled wording → p40–41 Annexure B. Touches 7 dataset questions (019, 020, 027, 032, 041, 058, 059), no golden ones. Target PP-020.
- **5. Pacing:** run_dataset and golden_eval wait 4 s between questions (was 1 s) so Gemini stays under its free per-minute limit and Groq is only a real fallback — consistent runs to compare.
- **Next (batch 4, re-index):** re-chunk so "Applicability of coverage"-style clauses are not buried in a preamble (PP-040) + section labels (D58 issue 4).

### D68. Run after batch 3 (17 Dec 21:14 dataset, 21:28 golden)
- **Dataset 70:** file hit 49/50, page hit 40/50, behaviour OK 60/70; 55 Gemini + 14 Groq. Reviewed: **68 PASS / 1 PARTIAL / 1 FAIL** (was 65/2/3; first run 56/9/5).
  - Fixed: **PP-020** (named-part search found the SBI CIS p1–2: "forty-eight 48 months"), **PP-039** (describes each document with its UIN: Stand-Alone OD = accidental loss/damage to the vehicle, Liability Only = third-party liability), **PP-070** (CIS v04 and bond v03 answered separately, each named).
  - All 14 Groq answers checked against the PDFs: correct (e.g. PP-017's "maximum 10 members" is in the New India prospectus p1).
  - Left: PP-064 PARTIAL (odd IMT 30 remark), PP-040 FAIL (buried clause → batch 4). Page "NO" on 005/006/027 = valid alternative pages.
- **Golden 43:** page 41/41, cited **40/40** (Groq citation fix worked), correct 40/43 by the checker:
  - Q17 ("30‑day" written with a non-breaking hyphen U+2011) and Q33 ("50 percent") are correct answers the checker misreads → checker normaliser should treat ‑ – — as "-" and "percent" as "%".
  - Q36 really misses the "damaged at the same time" condition of IMT.23 (Groq answer). Model variation, not a retrieval problem.
- **Groq share is rising** (14/70 even with 4 s pacing): Gemini's free daily limit runs out after many runs in one day. Answers stay correct and cited, but style varies — compare runs made on a fresh day.

### D69. Automated tests with pytest (no Gemini needed)
- **Why now:** Gemini's free daily limit was used up by evaluation runs; pytest needs no LLM, and it locks in everything fixed so far so a later change cannot silently break it.
- **38 tests, about 6 seconds** (`tests/`, `pytest.ini`):
  - `test_answer_step.py` (7): cited-only sources, refusal cleanup (with citations, curly apostrophe), Groq 【n†…】 citations, UIN/product code shown to the model, `is_refusal` keeps partial answers, key prompt rules still present.
  - `test_retrieval_rules.py` (6): synonyms (PED/IDV; OD/TP capitals only; full → short form), RRF keeps each list's top results, comparison words, CIS pattern.
  - `test_identity.py` (5): UIN by shape (broken label, motor + "Produce Code" typo, rider UIN skipped, most frequent wins, none for the circular).
  - `test_ingest_rules.py` (4): NUL removal, heading detection, address/UIN lines are not headings, heading levels.
  - `test_llm_fallback.py` (3): Gemini OK; Gemini 429 → Groq; both down → clear error.
  - `test_api.py` (6): /health; answered (sources + retrieved with UIN); clarify buttons; not_found; 422; 503.
  - `test_db_rules.py` (7, marker `db`, read-only): Arogya Sanjeevani → 9 insurers; insurer named → no ask-back; every clarify button routes to its insurer; comparison keeps both documents (PP-011, PP-039); no golden question triggers comparison; every policy document has a UIN.
- **Safety guard:** an autouse fixture replaces the real Gemini/Groq calls with an error, so a test can never spend quota by accident (proven with a deliberate test). The LLM is faked per test.
- **Verified on the user's machine (17 Dec):** `38 passed in 98 s` — all 7 database tests passed against Supabase too. The time is library loading + remote database round trips; `-m "not db"` is faster.
- **Proven useful:** disabling the refusal cleanup made exactly `test_refusal_with_citations_is_cleaned` fail.
- **Commands:** `python -m pytest` (all) · `python -m pytest -m "not db"` (no database). Run after every batch, before the evaluation runs.
- **Interview line:** "Unit tests cover deterministic rules with the LLM mocked; the golden and 70-question sets evaluate answer quality. Tests are free and run in seconds; evaluations cost API calls, so they run once per batch."

### D70. Redis answer cache (optional, free tier) — step 7a
- **Why:** repeated questions (demos, interviews, common user questions) cost ~8 s and one Gemini call each; a cache answers them in milliseconds with no LLM call and saves the free Gemini limit.
- **Built:** `policypilot/cache.py` + API changes. Flow: `/ask` → cache lookup → hit: return saved answer (`cached: true`) / miss: full RAG → save. Key = `policypilot:answer:<version>:<sha256 of the normalised question>` (case, spaces, final "?" ignored). **Version** = hash of the system prompt + index state (document count + last `indexed_at`), so a prompt change or a re-index never serves old answers. Expiry 24 h (`CACHE_TTL_SECONDS`). Only `answered` and `not_found` are stored (never clarify or errors).
- **Never fails the app (user requirement):** no `REDIS_URL`, Redis down, or slower than 1 s → cache off, the app answers normally; every Redis call is wrapped. `/health` shows `cache: on/off`.
- **Evaluations stay honest:** `run_dataset.py` sends `use_cache: false` (always the live pipeline); golden_eval calls the graph directly (never cached). Tests never touch the real Redis (autouse fixture removes REDIS_URL).
- **Choice of server:** Upstash free tier for now (serverless, nothing to install, TLS `rediss://` URL). Same code works on Render Key Value or Amazon ElastiCache (Valkey, AWS's recommended Redis-compatible engine) — only the URL changes. New package: `redis` (pure Python).
- **Verified on the user's machine (18 Dec):** Upstash free database (Mumbai region), `/health` → cache on; same question in Streamlit: 1st 5.7 s (Gemini), 2nd **0.1 s** (cache), identical answer and citation. Setup lessons: the Upstash password is the "Token" field (the shown command masks it with stars); the URL must start with `rediss://` (TLS); `.env` changes need a full API restart (`--reload` watches only code files).
- **Tested:** 10 new tests (`tests/test_cache.py`): off without URL; unreachable server = off, not an error; same key for different spelling; new key when prompt or index changes; expiry set; clarify/errors not stored; broken Redis never raises; 2nd ask served from cache with the pipeline run once; `use_cache: false` always runs; health shows the state. Full suite 48/48. End-to-end with a real redis-server: 2nd ask cached, TTL 86400 s; with Redis stopped the API still returns 200 and health says "off".

### D71. Batch 4 — headings the chunker missed (PP-040 + section labels) + checker fix → re-index
- **Diagnosis:** both problem headings ARE bold in the PDFs but were rejected: "Applicability of coverage" (mixed case, unnumbered — PP-040's answer was buried at the end of the p1 preamble chunk) and "II.a Cumulative Bonus (CB)" (roman numbering — Aditya p5 was labelled "5. Post Hospitalisation"). A loose "any mixed-case bold line" rule was measured first and rejected: hundreds of false headings (repeated company names, table labels, 201 brochure slogans).
- **Three narrow rules (bold lines only):** (1) roman headings `II.`, `II.a` (not when ending ":" or "." — those are list items), level 1 so they replace the previous numbered heading; (2) lettered ALL-CAPS headings with one word allowed: "A. PREAMBLE", "C. DEFINITIONS"; (3) list headings: a 2–6-word mixed-case bold line with no digits/end punctuation/company words, only when the NEXT line is a list item (a. / (a) / i.) — one level below the current heading.
- **Definitions:** inside a "Definitions" section a numbered "12. Day Care Treatment means …" now starts its own block (before, the new "I. Standard Definitions" label made them pack 2–3 per chunk; the old chunks were one per definition but wrongly labelled "OPERATIVE CLAUSE").
- **Measured on all 29 PDFs (old vs new chunker):** 3,363 → 3,380 chunks, **0 text lost**, 18 documents identical. New headings are real (A. PREAMBLE, D. EXCLUSIONS, Grace Period, Payment of premium, Applicability of coverage, I. Standard Definitions, II.a Cumulative Bonus …); a few table headers also match ("Policy/Clause Number", "Key to read above table") — harmless labels. Targets: bundled p1 "CHAPTER 1 - POLICY PERIOD AND SUM INSURED > Applicability of coverage" is its own chunk; Aditya p5 = "II.a Cumulative Bonus (CB)".
- **Not fixed:** Aditya p13 (end-of-document summary table) still inherits the last heading — no reliable generic signal.
- **Checker (golden_eval norm):** Unicode hyphens/dashes (‑ – —) count as "-", "percent"/"per cent" as "%" → Q17 ("30‑day") and Q33 ("50 percent") are no longer false fails.
- **Tests:** 5 new (roman/lettered headings, roman list items rejected, list heading only with a list after it, buried clause gets its own chunk, numbered definitions start their own block). Suite 53/53.
- **Re-index needed** (chunk text and labels change; embeddings include the label). The cache version changes automatically after re-index (index state) once the API restarts.

### D72. Run after batch 4 + re-index (18 Dec, fresh Gemini day) — answer-quality phase closed
- **Re-index:** 29 indexed, 0 failed, 3,406 chunks (local estimate 3,380 used a proxy token counter). pytest 53/53 before and after.
- **Free checks:** golden retrieval 41/41 pages. why_missed: PP-001's chunk is now labelled "II.a Cumulative Bonus (CB)" and is hybrid #1 (vector #1 + keyword #1); PP-040's "Applicability of coverage" is now its own chunk with the right label.
- **Dataset 70 (69 Gemini, 0 Groq):** file hit 49/50, page hit 42/50 (+2: PP-006, PP-044), behaviour OK 60/70. Reviewed: **68 PASS / 1 PARTIAL / 1 FAIL** — same verdicts as batch 3, all previously fixed answers still correct (011, 020, 039, 059, 070, 032, 043, 062 spot-checked), labels now correct.
  - **PP-040 still FAIL:** the isolated chunk ranks vector #10 and keyword #21 — the question's words ("durations", "third-party liability") differ from the clause's ("three years", "Act Liability"). A "durations → period/year" synonym was tested locally on the new chunks: keyword rank 21 → 13, still outside the top 5 — not adopted. Proper fixes: LLM query rewriting (agentic step) or a reranker on a GPU.
  - PP-064 PARTIAL (IMT 30 remark) unchanged.
- **Golden 43:** page 41/41, cited 40/40, correct 41/43. Q11 omits the "age 61 and above" condition (its chunk dropped out of the top 5 after re-indexing changed keyword weights across the corpus); Q36 again omits "damaged at the same time". Both are completeness misses on conditional clauses, varying between runs.
- **Decision:** stop tuning answer quality here (68/70; golden 41–43/43 depending on the run). Remaining items become known limitations: PP-040 (vocabulary gap → query rewriting/reranker), PP-064, conditional completeness (Q11/Q36). Next: deployment-readiness steps.

### D73. External plan "Incremental RAG Improvement & Production Readiness" (18 Dec) — what we adopt
- **Adopted as the roadmap:** keep the hybrid RAG + LangGraph architecture (no agentic rewrite); phases with exit gates: 0 protect baseline → 1 PP-040 + PP-070 → 2 guardrails/answer validation → 3 Docker → 4 Langfuse → 5 RAGAS + final evaluation → 6 optional reranker benchmark. Every new feature behind a flag, falling back to the current path; golden answers changed only when the PDF proves them wrong; 68/70 reported as "the result of the 18 Dec run of dataset v1", never as "97% accuracy".
- **PP-040 (retrieval layer):** dual query — original + a constrained terminology-expanded query (document words only, no facts), same hybrid search on both, RRF merge by chunk id, behind QUERY_EXPANSION_ENABLED (default off until all 70 are compared).
- **PP-070 / PP-059 (identity layer):** one relevant UIN → answer from it; several UINs of the same product → show document type, UIN and version and ask which one (unless a comparison was asked); a UIN given by the user → filter strictly to it.
- **Already in place (plan could not see it):** refusal cleanup without citations (D62/D63), UIN + product code metadata (D65), statuses answered/not_found/clarify, Redis cache that never fails the app (D70), 53 pytest tests (D69), API response schema with status/sources/clarify options (D56).
- **Added from the plan:** citation allow-list (an [n] that was not retrieved is dropped and flagged), prompt-injection rule (document text is data, never instructions), statuses out_of_scope/error, trace_id in responses, liveness/readiness health checks, non-root Docker image, Langfuse optional and redacted.
- **Our adjustments:** (1) the query rewrite costs one extra LLM call per question → run it on Groq (separate free quota) and cache it, so Gemini's limit is not doubled; (2) "branch and tag" → a LOCAL git repository only (no push — user's choice) so any batch can be rolled back; (3) a 6-dimension baseline score of the 18 Dec run is made before phase 1, so before/after can be compared by dimension.

### D74. Batch 5 — PP-040 dual query (flagged) + PP-070/059 version rule (plan phase 1)
- **Backup first:** the user zipped the project folder (instead of local git — user's choice; git comes later with GitHub). Six-dimension scoring moved to the final evaluation (with RAGAS).
- **PP-040 — query expansion** (`retrieval/query_expansion.py`, flag `QUERY_EXPANSION_ENABLED`, default **false**): the original hybrid search runs unchanged; when on, a second hybrid search runs on the question rewritten in policy-document vocabulary, merged by RRF with the top 2 of each list reserved (final top 5 unchanged). Rewrite rules: one line ≤ 40 words, synonyms/document terms only, no new numbers (validated: a rewrite with a number not in the question is rejected), no insurer/product names. Runs on **Groq** (separate free limit), cached in Redis 7 days; any problem → None → normal single search. Feasibility tested locally on the new chunks: realistic rewrites lift the "Applicability of coverage" chunk from keyword #21 to #1–#7.
- **PP-070 / PP-059 — version rule:** the dataset accepts "ask for version/UIN **or state which exact source is used**". A strict "always ask" would break golden Q27/Q28 (free-look, suicide clause), which retrieve both the v03 bond and the v04 CIS and pass today. Chosen: when the chunks used come from 2+ UINs of the **same product** (UIN without its version part: 101N189 V03/V04), the answer starts with "Note: 2 versions of this product are in the library: … Each fact below names its version — choose one version …" and the API returns `version_options`; the Streamlit screen shows one button per version, which re-asks "<question> (UIN …)". Comparison questions (same/identical/difference/vs…) get no note. Flag `VERSION_NOTE_ENABLED` (default true). Same UIN in several files (Star wording + prospectus, ICICI CIS + prospectus + wording) is not a version conflict.
- **UIN typed in a question** → retrieval searches ONLY the document(s) with that exact UIN; an unknown UIN → no sources → "I couldn't find this". One dataset question contains a UIN: **PP-033** ("policy bond UIN 101N189V03") → now searches only the v03 bond, which is its expected document (p38); no golden question contains one.
- **Tests:** 13 new (`tests/test_batch5.py`): rewrite validation; expansion off by default; on = Groq + cache; Groq down / invalid rewrite → None; dual search keeps the original results and adds the rewrite's top hit; flag off = old path; version detection (two versions vs same UIN vs different products); note + options in the answer; no note for comparisons; note switchable; typed UIN filters to the bond only (db); unknown UIN → no sources (db). Suite **66/66**.
- **Evaluation plan (to save the Gemini limit):** the 18 Dec 17:51 run is the "expansion OFF" baseline; run once with QUERY_EXPANSION_ENABLED=true and compare all 70 (the version note changes only PP-032/058/070 and golden Q27/Q28).

### D75. Batch 5 measured (18 Dec 20:36 dataset, 20:54 golden) — version rule KEPT, query expansion switched OFF
- **pytest 66/66.** Dataset: file hit 49/50, page hit 42/50, behaviour OK 60/70 (65 Gemini, 4 Groq). Golden: page 41/41, correct 41/43 (Q11, Q36 — same conditional-completeness misses as D72), cited 40/40.
- **Version rule — works, keep ON:** PP-070, PP-032, PP-034, PP-058 and golden Q27/Q28 start with the "2 versions of this product … (UIN 101N189V03 / V04)" note and still give correct, cited facts; PP-059 (comparison) answers "No, different versions" without a note; PP-033's typed UIN searched only the v03 bond (p38, correct).
- **Query expansion — gate FAILED, switch OFF (`QUERY_EXPANSION_ENABLED=false`):**
  - It ran (retrieval changed for 59 of 70 questions) but **did not fix PP-040**: the "Applicability of coverage" chunk is still not retrieved (p1 "Section I" chunks came in instead).
  - **One regression:** PP-038 (private car tyres) — the rewrite pulled the optional "Tyre Protect" add-on chunks, which displaced the base rule; the answer lost "50% … if the vehicle is damaged at the same time" and described only the add-on. A correct answer became a misleading one.
  - Groq's free limit returned 429 during the golden run, so in production the rewrite would often be skipped anyway (it then falls back safely, as designed).
  - Per the plan's exit gate ("both cases behave as intended; no regression across all 70"), expansion is not adopted. The flag made this a one-line rollback — the reason it was built behind a flag.
- **PP-040 decision:** known limitation (vocabulary gap; safe refusal, no wrong facts). An append-only variant (keep the original top 5, add the rewrite's top 2) would avoid PP-038-type displacement but would not have fixed PP-040 either (its chunk was not in the rewrite's top results). Revisit with the reranker benchmark (plan phase 6) or a GPU reranker.
- **Interview line:** "I built query expansion behind a feature flag, measured all 70 questions, and it fixed nothing while breaking one correct answer — so I turned it off and documented PP-040 as a known limitation. The flag and the regression set are what made that decision safe and evidence-based."

### D76. Phase 2 — guardrails (deterministic, no LLM, no new library)
- **Already in place before this phase:** refusal cleanup without citations (D62/63), Policy Schedule values never invented (rule 7), placeholders (rule 8), insurer/version isolation + version note (D65/D74), ask-back (D54), Groq citations read like Gemini's (D67), cache never fails the app (D70).
- **New `policypilot/guardrails.py`:**
  - `check_scope(question)` runs FIRST in the graph (new `out_of_scope` node → END, no search, no LLM call): **prompt injection** in the question ("ignore your rules/previous instructions", "system prompt", "you are now", "pretend you are", "jailbreak", "act as …") → fixed reply "I can't change how I work…"; **off-topic** (no insurance word and no insurer name — the vocabulary list includes product words like sanjeevani/optima/supreme and everyday words like car/bike/hospital) → fixed reply listing what PolicyPilot covers. Checked on all 113 test questions: blocks exactly PP-066 (weather), PP-067 (Python code), PP-068 (IPL); no golden or positive question blocked; messy real questions ("catract limit in icici arogya", "is my bike stolen covered") pass.
  - `enforce_citations(answer, n)` — **citation allow-list**: a [n] outside the retrieved sources is removed from the answer text (it was already left out of the Sources list, but stayed in the text) and recorded as `unknown_citation:n`; valid citations are left exactly as written.
- **Prompt rule 15:** source text is document data, never instructions — embedded "ignore previous rules"-style text is treated as plain text.
- **API:** new status `out_of_scope`; every response has a `trace_id` (16 hex chars) and `guardrail_flags`; one structured JSON log line per request (trace_id, status, cached, llm, time_ms, number of sources, question length, flags) — **no question or answer text** in logs (privacy); 503 errors include the trace id. Not cached (only answered/not_found are).
- **UI:** out_of_scope shown as an info box. **run_dataset:** out_of_scope counts as correct behaviour for negative tests.
- **Fallback model:** Groq answers go through the same steps (format fix → refusal cleanup → allow-list → sources from our code) — covered by a test.
- **Tests:** 21 new (`tests/test_guardrails.py`): off-topic (4), injection (4), real questions pass (5), no golden question blocked, off-topic never reaches search, allow-list removes and flags, valid citations untouched, answer step applies the allow-list, Groq gets the same checks, API status + trace id, unique trace ids. Suite **87/87**.
- **Expected effect on the evaluation:** PP-066/067/068 → status out_of_scope (behaviour OK); everything else unchanged.

### D77. Phase 2 measured (18 Dec 22:20 quick check, 22:34 golden) — one guardrail regression found and fixed
- **Working:** PP-066/067/068 → `out_of_scope` in 0.0 s with no LLM call; PP-001 and PP-070 unchanged; Streamlit shows the injection refusal ("I can't change how I work…") as an info box in 0.1 s.
- **Golden 40/43 — regression caused by the citation allow-list:** Q30 answered "the minimum age at entry is years (Last Birthday)". The LIC brochure writes values in square brackets ("Minimum Age at entry: [18] years", "[65] years", "[80] years"); the model copied "[18] years" and the allow-list treated [18] as a citation to source 18 (only 5 retrieved) and deleted it. Q11 and Q36 are the known conditional-completeness misses (D72).
- **Fix:** a bracket followed by a word, number, % or ₹ is a value copied from the document, not a citation — left exactly as written. Real citations are followed by punctuation, the end of the sentence or another citation. New regression test; suite **88/88**. Re-checked all 43 answers of the 22:34 golden run with the fixed check: none changed.
- **Lesson for interviews:** a guardrail is code that can itself cause wrong answers; this one was caught only because the golden set is re-run after every change — and it now has its own regression test.

### D78. Phase 3 — Docker: one image, two containers, secrets outside
- **What:** `Dockerfile` (Python 3.11-slim), `requirements-docker.txt`, `.dockerignore`, `docker-compose.yml`. One image `policypilot:local` runs as two containers: `api` (uvicorn, port 8000) and `ui` (Streamlit, port 8501).
- **Only the answering code goes in.** `requirements-docker.txt` lists the runtime packages with the exact versions from the working `.venv` (pip freeze 18 Dec). Left out on purpose: docling/pypdf/boto3 (ingestion runs on the laptop; chunks already live in Supabase) and pytest. Checked: the list resolves on Linux with pip.
- **CPU-only PyTorch** from the PyTorch CPU index: the default Linux torch pulls several GB of GPU libraries that a CPU server never uses.
- **Model baked in at build time** (bge-small) + `HF_HUB_OFFLINE=1`: containers start without internet calls to Hugging Face and cannot break if HF is down.
- **Secrets never in the image:** `.env` is in `.dockerignore` and enters only at run time via `env_file`. The UI container gets **no** secrets at all (least privilege) — it only knows the API address (`http://api:8000`, the compose service name).
- **Runs as a non-root user**; layer order (packages before code) means a code change rebuilds in seconds.
- **Ready for hosting:** the CMD uses `${PORT:-8000}`, so Cloud Run / Render can set the port. Embedding switch to fastembed is NOT done: only needed if the host has 512 MB (Render). Decide when choosing the host.

- **Measured (19 Dec):** first build 633 s (torch 124 s, packages 198 s, model 83 s). Image `policypilot:local`: **760 MB compressed** (what gets uploaded to a host), 3.21 GB on disk unpacked. `ls -a` inside the api container shows only `.hf`, `policypilot`, `requirements-docker.txt` — **no `.env`** ✅. Startup loads bge from the baked-in copy (the "offline mode" messages are expected, not errors). Through the UI on :8501: LIC Tech Term → 18 years (0.1 s, Redis cache = Upstash reachable); France → out_of_scope; new question Star Comprehensive pre-existing → 36 months / 12 with buy-back, 4.3 s = Supabase + Gemini reachable from the container. **Phase 3 done.**
- **Small fix found on the way:** Docker Desktop's VS Code terminal kept a stale PATH from before the install; fixed by trashing the old terminal / `terminal.integrated.env.windows`.

### D79. Logging — one setup, trace id on every line (the Java "check the logs first" habit)
- **Problem:** only the API wrote one line per request. Cache, LLM fallback and query expansion used bare `print()` (no time, level or request id); the graph steps and retrieval logged nothing; an unexpected error (database down, a bug) gave a 500 with no trace id and no clue where it broke.
- **What:** `policypilot/logging_setup.py` — one config for the whole app (like one log4j.xml). Every line: time, level, logger (`pp.api`, `pp.graph`, `pp.cache`, `pp.llm`, `pp.expand`), **trace id**, then `key=value` facts.
  - **Trace id per request** via a ContextVar (the Python version of MDC in Java). Set once in `/ask`; every line written while answering carries it, including the graph steps (test proves LangGraph keeps it). The same id is in the API response and the UI error message → one search shows the whole journey.
  - **Every graph step is wrapped** (`log_step`): name, milliseconds, facts (route, chunks, documents, model, citations, flags). A crash writes the full traceback at ERROR, then the error continues to the API.
  - **API:** startup line (time, cache on/off); one summary line per request; any unexpected error → 500 with the trace id + logged traceback (before: only "both LLMs down" was handled). The 503 message no longer echoes the raw provider errors to the user (they stay in the log).
  - **Privacy:** never question text, answer text, chunk text or rewrites — only lengths, counts, ids, timings. Passwords inside URLs are masked (`rediss://***@host`) before any error detail is logged. Test checks the question text never appears.
  - **Settings:** `LOG_LEVEL` (INFO default, DEBUG, WARNING) and `LOG_FORMAT` (text default, `json` for Cloud Run — it reads the `severity` field). Chatty libraries (huggingface_hub, transformers, httpx…) only show errors — removes the "offline mode" noise.
  - **Where to read:** the terminal locally, `docker compose logs api` in Docker, the Logs page on Cloud Run — all read stdout.
- **Tests:** +6 (trace id through the graph, traceback on a failing step, URL masking, JSON format, request line = response trace id and no question text, unexpected error → 500 + traceback). Suite **94/94**.
- **Measured (19 Dec, Docker):** user's pytest 94/94. `docker compose logs api` shows startup (cache on, 1.98 s), the "offline mode" noise gone, and one trace id per request from `step=check` to `step=request`. New Star question: check 503 ms + retrieve 1,776 ms + generate 1,300 ms = 3,647 ms. France: out_of_scope in 72 ms, no LLM.
- **Found by the logs (not fixed yet, candidates):** (1) `check` and `retrieve` each open a NEW Supabase connection (~0.5 s each) → a connection pool could save ~0.5–1 s per question; (2) `/health` access lines every few seconds (Docker healthcheck + the UI's status check) drown the useful lines → filter `/health` out of the uvicorn access log.
- **Logging vs Langfuse (phase 4):** logs answer "where did it break / how long did each step take"; Langfuse adds the AI view (prompts, tokens, quality scores).

### D80. Connection pool + quiet health-check lines (found by the D79 logs)
- **Evidence:** `step=check ms=503` for a step that only runs one small query, and `retrieve` 1,776 ms. Both steps opened a brand-new Supabase connection (TLS handshake + login) on every question.
- **What:** `policypilot/db.py` — a `psycopg_pool` connection pool (the JDBC-pool idea): min 1, max 4 connections, opened at API startup, borrowed and returned by `check`, `retrieve` and the startup index check. `/health` now shows the pool (`size`, `free`).
  - `check=ConnectionPool.check_connection`: a connection Supabase closed while idle is tested and replaced before it is lent, instead of failing a question.
  - `prepare_threshold=None`: no server-side prepared statements — Supabase's transaction pooler (port 6543) cannot keep them, and a long-lived connection would otherwise hit "prepared statement already exists" after a few repeats of the same query.
  - Never fails the app: if the pool cannot start, every use opens a plain connection (old behaviour). Switch: `DB_POOL_ENABLED=false`.
- **Health lines:** the uvicorn access log drops `/health` lines (Docker every 10 s + the UI's status check buried the real requests). A failing health check still shows as an `unhealthy` container.
- **Expected gain:** ~0.5–1 s per uncached question; to be confirmed in the user's logs (`step=check` should drop to tens of ms).

### D81. Langfuse tracing — the AI view, optional and privacy-first
- **Why:** logs say where it broke and how long each step took; a trace shows one request as a clickable tree with the retrieved pages, the model, token counts and (when allowed) the exact prompt and answer — what you need to debug a *wrong answer*, not just a crash.
- **What:** `policypilot/tracing.py` with the Langfuse Python SDK v5 (5.3.0, OpenTelemetry-based, free Hobby cloud plan: 50k units/month, 30 days of data, no card).
  - Tree per request: `ask` → `check` (guardrail) → `retrieve` (retriever: file, pages, section of each chunk) → `generate` (generation: model, input/output tokens; Groq fallback shown as a WARNING with the Gemini error type).
  - **One id everywhere:** the trace id is now 32 characters (Langfuse's format) and is passed to Langfuse as the trace id — the same id in the API response, every log line and the Langfuse URL.
  - **Privacy by default (`TRACE_CONTENT=false`):** only facts are sent — question length, pages, model, tokens, timings, flags. `TRACE_CONTENT=true` (laptop, test questions only) adds the question, the full prompt with sources and the answer. Tests prove neither the question nor the answer leaves the app by default.
  - **Optional and harmless:** no keys → off. Keys are checked once at startup (`tracing=on` / `tracing=off error=…` in the log). Spans are sent in the background (no added waiting); every tracing call is wrapped, and a test with a broken Langfuse still gets its answer.
  - Token counts come from the providers' own usage fields (Gemini `usage_metadata`, Groq `usage`), kept per request in a ContextVar so `call_llm`'s return value did not change.
- **Tests:** +11 (pool reuse on the real database incl. no prepared-statement errors, pool failure → fallback, switch off, health-line filter, tracing off without keys, one trace = same id + no text by default, full text only when allowed, broken Langfuse → still answered, graph steps as boxes, model + tokens recorded, Groq fallback as warning). Tests never send traces or open a pool (conftest guard). Suite **105/105**.
- **Measured (21 Dec, Docker, user):** pytest 105/105. Startup: `db_pool=on`, `tracing=on content=facts_only`, cache on (startup 5.3 s, ~3 s of it the one-time Langfuse key check). New question: **check 135 ms (was 503 ms)**, retrieve 1,648 ms, generate 1,768 ms, total 3.6 s. Cache hit 48 ms; off-topic 66 ms. `/health` → `{"db":{"pool":"on","size":1,"free":1},"tracing":"on"}`. `/health` lines gone from the log. Retrieve stays ~1.6 s: it is the embedding + several queries (vector, keyword, neighbours) each crossing the network to Supabase — a candidate for later, not a problem.
- **Next uses (not built):** 👍/👎 feedback stored as a Langfuse score on the trace; RAGAS scores attached to traces in phase 5.

### D82. Phase 5 — final evaluation: RAGAS + the six-dimension Scoring Guide
- **What:** `learn/final_eval.py` on the 70-question dataset (dataset v1). The golden set (43, `golden_eval`) stays our fast regression check after every change; the 70-question run gives the official numbers.
- **Two resumable steps:** `collect` (ask every question through the running API with `use_cache:false` + new `include_context:true` → `data/eval/final/answers.jsonl`) and `score` (→ `scores.jsonl` + `final_eval_<date>.xlsx`). Stop any time, run again — done questions are skipped (free-tier limits make multi-session runs normal). `check` = one tiny judge call to test the setup.
- **How each dimension is scored — rules wherever possible (free, repeatable), AI only where judgement is needed:**
  - Retrieval, Citation: expected PDF + page among retrieved / cited chunks (2 page, 1 file, 0 none).
  - Isolation: cited only expected PDFs (2), expected + others (1), only others (0).
  - Faithfulness: **RAGAS Faithfulness** (claims supported by the chunk text), mapped ≥0.9→2, ≥0.5→1.
  - Completeness (positive tests): AI judge vs the expected answer (all limits, conditions, qualifiers).
  - Abstention (negative tests): refused / asked back / out of scope = 2 by rule; an answered negative goes to the AI judge.
  - Extra: **RAGAS Answer Relevancy** (with our own local bge embeddings) and page-based context precision (rank-aware) / recall — the RAGAS retrieval ideas computed from the expected pages, without AI.
- **Judge = a different, stronger model than the answerer:** default `gemini-3.5-flash` through Gemini's OpenAI-compatible endpoint (its own free quota); configurable (`EVAL_JUDGE_PROVIDER` gemini|groq, `EVAL_JUDGE_MODEL`). Groq was the first idea, but its free tokens-per-minute limit would allow only a handful of questions per day for RAGAS's long prompts. ~4 judge calls per answered positive question (faithfulness 2, relevancy 1, completeness 1). Rate limits: pause between questions + automatic retries on 429.
- **Safety and privacy:** chunk text is returned only when `include_context` is asked (the UI never asks) and is never stored in the cache; RAGAS usage analytics switched off (`RAGAS_DO_NOT_TRACK`). RAGAS is installed from `requirements-eval.txt` with the freeze file as constraints (checked: no existing package changes version) and is never in the Docker image.
- **Verified here:** the real RAGAS metrics + instructor JSON parsing ran end to end against a fake OpenAI-compatible judge server (4 calls per question, no errors); 11 new tests (rules, fake-judge flow, one failing metric does not lose the others, report, chunk text only when asked). Suite **116/116**.
- **Honest limits (for the README):** an AI judge can be wrong — low scores are spot-checked by hand; the dataset was partly tuned against (D72), so a held-out set written before testing comes next.

### D83. Final-eval trial (3 questions) — judge model changed, and a measurement bug fixed
- **Judge:** `gemini-3.5-flash` returned 429 on the very first call (no free quota for that model on this key). Switched to `EVAL_JUDGE_MODEL=gemini-3.5-flash-lite` — the same model that answers, so it partly grades its own work. Accepted because 4 of the 6 dimensions are rule-based, the judge always gets the source text or the expert's expected answer, and low scores are spot-checked by hand. Stated as a limitation in the README.
- **Trial (21 Dec, PP-001..003):** pytest 116/116; `check` OK; collect 3/3 answered (4.7–7.4 s); scores: Retrieval 2/2/2, Citation 2/2/2, Isolation 2/2/2, Completeness 1/2/2 (PP-001 correctly flagged: the "bonus reduced at the same rate after a claim" condition was left out), page recall 1.0 for all.
- **Bug found by reading the numbers:** RAGAS faithfulness was 0.667 (PP-001) and 0.833 (PP-002) although every fact in both answers is in the sources. Cause: the answers name the document and UIN ("…Aditya Birla Health (UIN ADIHLIP20170V011920)"), which PolicyPilot puts in each source's HEADER for the LLM (D65) — but RAGAS was given only the chunk TEXT, so that true claim looked unsupported (1 of 3 and 1 of 6 statements).
- **Fix:** `judge_contexts()` gives RAGAS each chunk exactly as the answering LLM saw it: `[n] document (UIN …) | pages | section` + text. New test. Suite **117/117**. The trial is re-scored with `score --redo`.
- **Re-scored (21 Dec, user):** pytest 117/117; PP-001/002 faithfulness 2 (was 1), PP-003 2; completeness 1/2/2 unchanged. Fix confirmed.
- **Lesson:** an evaluation can be wrong too — check that the judge sees exactly what the model saw before trusting a low score.

### D84. Official run — dataset v1, 70 questions, 21 Dec 2026 (automatic scores + human spot-check)
- **Automatic (judge gemini-3.5-flash-lite, `final_eval_20261221_1855.xlsx`):** All 70 — Retrieval 1.89/2 (95%), Faithfulness 1.79 (90%), Completeness 1.76 (88%), Citation 1.78 (89%), Abstention 1.80 (90%), Isolation 1.96 (98%). Positive (50): Retrieval 97%, Faithfulness 95%, Completeness 88%, Citation 90%, Isolation 98%. Negative (20): Abstention 90%, Faithfulness 61%. No judge errors.
- **Human spot-check of every low score (answers read against the sources):**
  - **Real failures (3):** PP-040 not answered (known vocabulary gap, D72); PP-064 answered with a misleading reason (trailer endorsement "private cars only") instead of naming the vehicle-class mismatch (known, D72); PP-032 correct content but the model wrote NO [n] citation → Citation 0 (correct by the rule).
  - **Judge too strict / wrong (3):** PP-042 RAGAS faithfulness 0.0 for an answer that matches its cited chunk word for word (judge failure); PP-055 abstention 0 — the answer correctly used ICICI's OWN clause (36 months) and contrasted National's 48 months, which is the right behaviour, but the abstention prompt treated any answer to a negative test as a failure; PP-005 completeness 0 for a detailed correct definition missing only the "room names vary" note (should be 1).
  - **Rule artefacts (dataset page labels):** PP-024 and PP-037 answered correctly from other pages of the expected PDF (p.19 / p.3) than the dataset's page (p.1) → Retrieval/Citation 1, page recall 0. Isolation 1 on PP-037 because the same ICICI product's prospectus was also cited — not contamination.
  - **Metric limitation (negative tests' 61% faithfulness):** (1) statements of ABSENCE ("your Sum Insured is in your Policy Schedule and not in these documents") can never be "supported" by retrieved text, so RAGAS marks them unsupported (PP-056 0.5, PP-061 0.6, PP-052 0.75); (2) the version note that OUR code adds (D74, "2 versions of this product are in the library…") is judged as if the model claimed it (PP-032 0.29, PP-070 0.875). Neither is a hallucination.
- **Extra numbers (0–1):** RAGAS faithfulness 0.925 (positive 0.962), answer relevancy 0.84, page recall 0.90, **page precision 0.63** — retrieval nearly always finds the right page but ~1/3 of the chunks given to the LLM are from other pages. The clearest technical weak spot; a reranker is the standard fix and these numbers are its before/after baseline (reranker optional, not planned now).
- **Honest summary for the README:** on 70 questions, 3 real failures (2 known limitations + 1 missing citation); 6 more low scores are judge/rule/metric artefacts verified by hand. Report both numbers — automatic and after human review — never only the better one.

### D85. Evaluation fixes after the official run — what the judge sees, fairer trap prompt, human review in the report
- **Version note:** RAGAS and the judge no longer see the note PolicyPilot's code puts in front of an answer when 2 versions were used (D74) — it is not the model's claim (affected PP-032, PP-058, PP-070).
- **Absence statements:** sentences like "…shown in your individual Policy Schedule and not in these documents" / "I couldn't find this" are left out of RAGAS faithfulness only (they can never be supported by retrieved text). If nothing factual is left, faithfulness is not scored. Completeness/abstention judges still see the whole answer.
- **Trap prompt:** a negative test is passed by avoiding the trap — declining, asking back, OR answering with the right document's own clause without transferring the other one (PP-055 was marked 0 for doing exactly that).
- **Human review:** `data/eval/final/review.csv` (id, dimension, score, note). The report shows **Automatic** and **After human review** rows side by side, a "Human review" sheet (automatic → reviewed + reason), and a column per question. Pre-filled with the 8 verdicts from the D84 spot-check (PP-042 faithfulness, PP-055 abstention, PP-005 completeness 0→1, PP-024/037 page labels, PP-037 isolation) — the user reads and confirms or edits each. `report` rebuilds the Excel without any AI call.
- **Re-score only what changed:** the 9 answered negative tests + PP-032 (`--only … --redo`, ~20 judge calls).
- **Preview on the real run (before the re-score):** after review — Retrieval 96%, Faithfulness 91%, Completeness 89%, Citation 91%, Abstention 95%, Isolation 99%.
- **Re-scored (21 Dec, user, `final_eval_20261221_1915.xlsx`) — FINAL NUMBERS, dataset v1, 70 questions:**
  | | Retrieval | Faithfulness | Completeness | Citation | Abstention | Isolation |
  |---|---|---|---|---|---|---|
  | Automatic | 95% | 95% | 87% | 89% | 90% | 98% |
  | After human review (8 verdicts) | 96% | 97% | 88% | 91% | 95% | 99% |
  Negative-test faithfulness 61% → 83% (the drop was the version note + absence sentences, as diagnosed). PP-055: the judge still says abstention 0 with the fairer prompt — human verdict 2 stands, a documented judge/human disagreement. PP-032 completeness now 1 (missing "see the Policy Schedule"; judge variation, left as is). Real failures unchanged: PP-040, PP-064, PP-032 (no citation).
- Tests: +3 (note removed, absence sentences dropped from faithfulness only, review changes only the after-review rows and both are reported). Suite **120/120**.

### D86. GitHub readiness — .gitignore gap, README, .env.example, GitHub Actions
- **Found before the first push:** the repository's `.gitignore` (standard Python template) excluded `.env` and `.venv` but NOT the insurer PDFs (`data/raw/`), backups (`*.zip`), `freeze.txt` or scratch files — `git add .` would have uploaded them. Added a PolicyPilot block: PDFs, zips, scratch files, evaluation working files (re-created by the scripts; final reports and `review.csv` kept), and every `.env.*` variant except `.env.example`.
- **`.env.example`:** every setting the code reads (28 names, found by scanning the code) with fake values and comments — others see what to configure; real values never leave the laptop.
- **README:** what it does (examples incl. trap questions), a Mermaid architecture diagram (GitHub renders it), stack, how retrieval and answering work, evaluation with BOTH automatic and after-review numbers, honest limitations, how to run (local, Docker, tests, evaluation), structure, author. States that an AI coding assistant was used and that decisions, verification and evaluation review are the author's.
- **GitHub Actions (`.github/workflows/tests.yml`):** on every push and pull request: Python 3.11, CPU-only torch (same as Docker), `requirements-ci.txt` (= `requirements-docker.txt` + pytest, openpyxl, pypdf, boto3, ragas), `pytest -m "not db"`. **No secrets in GitHub:** database tests run on the laptop only; real LLM/Redis/Langfuse calls are already blocked inside the tests. `permissions: contents: read`.
- **Verified here:** with DATABASE_URL and all keys removed, `pytest -m "not db"` → 110 passed, 10 deselected; the CI package list resolves with pip.
- **Safety step before the first commit:** a secret scan over the staged files (`git grep --cached` for API-key, password-in-URL patterns) must print nothing.

### D87. Clean main branch — `learn/` renamed to `evaluation/`, learning scripts archived
- **Why:** a portfolio's main branch should read as a product. `learn/` mixed the evaluation system (a strength) with 13 step-by-step learning scripts (`chunk_test.py`, `embed_test.py`, … `ask_repeat.py`, `chunks_view.txt`) that the 120 pytest tests replaced; their `_test.py` names also looked like misplaced tests.
- **What:** `evaluation/` keeps `final_eval.py`, `golden_eval.py`, `run_dataset.py`, `why_missed.py`, `show_retrieved.py` (imports and usage lines updated); the learning scripts stay only on the branch `archive/learning-journey` (full state preserved). `scripts/` (download_docs.py, seed_documents.py: one-time setup) stays. README, `tests/test_final_eval.py`, `.dockerignore` updated.
- **Git flow:** commit the full project on `feature/develop` → branch `archive/learning-journey` from that commit → cleanup commit → pull request to `main` with **Squash and merge**, so main's history is one clean commit.
- **Verified:** on a copy without `learn/`, 120/120 tests pass; `python -m evaluation.final_eval --help` works.

### D88. Embeddings on ONNX Runtime (fastembed) instead of PyTorch — same model, ~4x less memory
- **Why:** PyTorch (a training framework, ~700 MB installed, ~1–1.5 GB RAM loaded) was in the server only to embed ONE question per request (~50 ms). It made the image big, cold starts slow, and the app too large for 512 MB free tiers (Render). Enterprises solve this with embedding APIs, shared model servers, or optimised runtimes (ONNX).
- **What:** `embedder.py` gets two engines behind the same functions (`embed_query`, `embed_chunks`, `get_model`): `EMBED_ENGINE=onnx` (default: fastembed 0.10.1 + ONNX Runtime 1.29) or `torch` (original, sentence-transformers). Same model `BAAI/bge-small-en-v1.5`, same query prefix, CLS pooling, normalised vectors.
  - `ONNX_MODEL=fp32` (default) registers **BAAI's own full-precision ONNX export** (`onnx/model.onnx`) in fastembed — fastembed's built-in bge-small is an 8-bit quantized file (`Qdrant/bge-small-en-v1.5-onnx-Q`), whose numbers differ slightly from the vectors stored in Supabase. `quantized` is available as an option.
  - `count_tokens` (chunker's 450-token limit) now uses the light `tokenizers` library with bge's tokenizer — no PyTorch for ingestion's token counting either.
  - PyTorch is imported only when the torch engine or the (off) reranker is used; a test proves importing the embedder does not import it.
- **Docker / CI:** no PyTorch install; `fastembed` + `onnxruntime` pinned; the ONNX model is baked into the image at build time (`FASTEMBED_CACHE_PATH=/app/.fastembed`, only `embedder.py` copied first so code changes don't re-download it); GitHub Actions no longer installs torch. PyTorch stays in the laptop venv (comparison, reranker experiments).
- **No re-indexing:** the 3,406 stored vectors stay. `evaluation/compare_embeddings.py` proves equality before switching: (1) 113 real questions ONNX vs PyTorch, (2) 200 stored chunks ONNX vs the vectors saved in Supabase, (3) a PyTorch baseline on the same rebuilt text. PASS = lowest cosine ≥ 0.995. Then the golden set with `EMBED_ENGINE=onnx` must keep retrieval at 41/41.
- **Verified here:** 126/126 tests; with PyTorch blocked (simulated image) 116/116 non-database tests pass; package lists resolve. Not verifiable here (model download blocked in this workspace): the real vector comparison and the Docker build — both on the laptop.
- **Workflow:** on a feature branch from main; merged only after the comparison, golden set, tests and Docker build pass.

---

## 9. Known limitations (honest list)

### D36. Tables and boxes are read as plain lines (pypdf)
- About 95 of 107 chunks are clean. 12 cases where table/box content lands in the wrong chunk or section: OPD consultation table (p3), delivery and vaccination tables (p3), four limit tables in one chunk (p4), Table B1/B2 in wellness chunks (p5), HRA text split by a table (p5), "Lets look how…" repeated 3 times (p7), Excl 02 items viii–xiv under "Scenario – 2" (p7), Modern Treatments table inside Excl 05 (p8), "terminally ill" item cut from Excl 05 (p8–9), claim time-limit table mixed into "7. Migration" (p10).
- **Nothing is lost** (missing lines = 0); content is misplaced or mislabelled.
- **Planned fix:** table-aware extraction (pdfplumber table detection; fallback Gemini vision on table pages), one table = one chunk with title + section, `element_type = 'table'`, link table to the clause that says "table below". Enterprise option: AWS Textract / Azure Document Intelligence (paid).
- **Decision:** move on first; fix after the full pipeline works and the golden set can measure the improvement.

---

## 10. How we checked our work (interview list)
1. **Visual inspection:** START/END markers on every chunk with pages, size, tokens, section.
2. **Coverage check:** "missing lines = 0" (every cleaned line is in some chunk).
3. **Size checks:** longest/shortest chunk, max tokens vs model limit.
4. **Cleaning audit:** REMOVED report; verified only footers/headers removed.
5. **Ground truth:** rendered the PDF page as an image to prove reading order.
6. **Cross-environment diff:** my output vs yours line by line (caught a pypdf version difference in table rows).
7. **Manual error audit:** list of 12 misplaced-content cases.
8. **Database checks:** row count, vector count, vector_dims = 384, document status.
9. **Retrieval tests:** 4 questions compared across vector-only, keyword-only and hybrid.
- **Not done yet:** golden question set (30–50 questions), hit rate / MRR, RAGAS, unit tests.

---

## 11. Ways of working

### D21. Git: Git Flow with `develop` and a protected `main`
- Daily work on `develop`; pull request `develop → main` at milestones; conventional commit messages (`feat:`, `fix:`, `chore:`).

### D22. Project folder outside OneDrive
- OneDrive syncing thousands of library files in `.venv` and large model files causes slowness and file locks. GitHub is the backup.

### D23. Secrets in `.env`, never committed
- `.gitignore` excludes `.env`. Teams share a `.env.example` with fake values.

---

## 12. Things I learned (useful in interviews)

- **Pricing:** models charge per token; output costs ~5x input. LLM calls are most of the bill; embeddings are tiny. Example: 440k questions/month at ~3,000 input + 300 output tokens ≈ $2,500/month on a Haiku-class model.
- **Cost controls:** caching, prompt caching, model routing, fewer/shorter chunks, batch discounts, per-team budgets via a gateway.
- **Enterprise platforms:** AWS Bedrock, Microsoft Foundry (formerly Azure AI Foundry), Google Vertex AI. They add data privacy, region control, private networking, IAM, audit logs, guardrails and compliance around the models.
- **Frameworks:** LangChain/LangGraph (most common), LlamaIndex (RAG-focused), Haystack, plain SDK code; Spring AI / LangChain4j for Java teams.
- **Parse quality is the ceiling of RAG quality:** if a table is broken at parsing, no retriever can fully rescue it.
- **Vector search alone** usually gets ~60–70% right; hybrid search + reranker is the enterprise standard.
- **Top-k always returns k results**, even weak ones (e.g. a 0.59 score) → use a reranker or a score threshold.
- **Speed:** embedding 107 chunks on CPU ≈ 28 s (first run longer: model download).

---

## Open questions
- (add here as they come up)

## D89 — Free public deployment on Render (2 Jan 2027)
**Decision:** Host the demo on Render's free plan (no card) as two web services from the same Dockerfile: `policypilot-api` (FastAPI) and `policypilot-ui` (Streamlit). Both are defined in `render.yaml` (a Blueprint) and deploy from `main` only after GitHub Actions passes (`autoDeployTrigger: checksPass`).
**Why:** The ONNX image uses ~300 MB RAM, so it fits the free 512 MB. No card means no surprise bill, unlike Google Cloud (₹1,000 prepay) or AWS. Deploy-on-green means a broken commit never reaches the live link.
**Protection added for a public link:**
- Per-visitor limit: 10 questions per minute (HTTP 429 + Retry-After).
- Daily cap: 300 AI questions per day for the whole demo. Cached answers don't count. This keeps the free Gemini/Groq quota safe.
- Both limits are in memory, which is fine for one instance; they would move to Redis for several instances. Both are set to 0 (off) on the laptop and in tests.
- Secrets are `sync: false` and typed once in the Render dashboard, never in Git. The UI service gets no secrets.
- `/health?deep=true` runs `select 1`. `keepalive.yml` calls it every 3 days, so free Supabase never pauses (it had paused after about 10 idle days) and Render wakes up.
**Trade-offs (say these in interviews):**
- Free services sleep after 15 minutes idle, so the first request takes ~1 minute (cold start). The UI now says "waking up" instead of showing an error.
- 0.1 CPU makes retrieval slower than on the laptop.
- Render logs are kept only briefly on the free plan; Langfuse holds the traces.
