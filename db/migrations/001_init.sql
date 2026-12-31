-- 001_init.sql : PolicyPilot initial schema

-- Extensions
create extension if not exists vector;   -- pgvector: stores and searches embeddings

-- Helper: keep updated_at current on every UPDATE
create or replace function set_updated_at() returns trigger
language plpgsql as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- 1. INSURERS
create table insurers (
  id          uuid primary key default gen_random_uuid(),
  name        text not null unique,
  short_code  text unique,
  website     text,
  created_at  timestamptz not null default now()
);

-- 2. DOCUMENTS: one row per PDF
create table documents (
  id             uuid primary key default gen_random_uuid(),
  insurer_id     uuid references insurers(id) on delete restrict,
  title          text not null,
  doc_type       text not null check (doc_type in
                   ('policy_wording','prospectus','regulation','faq','claim_guide','internal_guideline')),
  policy_type    text check (policy_type in ('health','term_life','motor','travel','general')),
  product_name   text,
  version        text,
  effective_date date,
  source_url     text,
  file_name      text not null,
  file_hash      text not null unique,          -- SHA-256 of the file: same file is never indexed twice
  page_count     int,
  language       text not null default 'en',
  access_level   text not null default 'public' check (access_level in ('public','agent','underwriter')),
  status         text not null default 'pending' check (status in ('pending','processing','indexed','failed')),
  error_message  text,
  indexed_at     timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);

create trigger trg_documents_updated_at
  before update on documents
  for each row execute function set_updated_at();

create index idx_documents_policy_type on documents(policy_type);
create index idx_documents_status      on documents(status);

-- 3. CHUNKS: the searchable pieces
create table chunks (
  id               uuid primary key default gen_random_uuid(),
  document_id      uuid not null references documents(id) on delete cascade,
  chunk_index      int  not null,                -- order within the document
  content          text not null,
  content_hash     text not null,                -- SHA-256 of content: skip unchanged chunks
  token_count      int,
  page_start       int,
  page_end         int,
  section_title    text,                          -- e.g. "Section 4 - Exclusions"
  element_type     text not null default 'text' check (element_type in ('text','table','ocr')),
  policy_type      text,                          -- copied from documents: fast filtering, no join
  access_level     text not null default 'public',-- copied from documents: security filter at search time
  embedding        vector(384),                   -- bge-small-en-v1.5 output size
  embedding_model  text,                          -- which model made the vector (needed when you switch models)
  fts              tsvector generated always as
                     (to_tsvector('english', coalesce(section_title, '') || ' ' || content)) stored,
  metadata         jsonb not null default '{}'::jsonb,  -- anything extra, without schema changes
  created_at       timestamptz not null default now(),
  unique (document_id, chunk_index)
);

create index idx_chunks_document  on chunks(document_id);
create index idx_chunks_filters   on chunks(policy_type, access_level);
create index idx_chunks_hash      on chunks(content_hash);
create index idx_chunks_fts       on chunks using gin (fts);                          -- keyword search
create index idx_chunks_embedding on chunks using hnsw (embedding vector_cosine_ops); -- vector search

-- 4. INGESTION RUNS: audit log of indexing jobs
create table ingestion_runs (
  id                 uuid primary key default gen_random_uuid(),
  started_at         timestamptz not null default now(),
  finished_at        timestamptz,
  status             text not null default 'running' check (status in ('running','succeeded','failed')),
  documents_seen     int not null default 0,
  documents_indexed  int not null default 0,
  documents_skipped  int not null default 0,
  chunks_created     int not null default 0,
  error_message      text
);

-- Security: block access through Supabase's public API keys.
-- Our Python backend connects directly as the database owner, so it is not affected.
alter table insurers       enable row level security;
alter table documents      enable row level security;
alter table chunks         enable row level security;
alter table ingestion_runs enable row level security;