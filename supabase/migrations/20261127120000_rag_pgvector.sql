-- F6.2: vector store de produção da fábrica (Supabase + PGVector), no lugar do índice FAISS local.
--
-- Duas coleções no formato usual de vector store (content, metadata, embedding):
--   manual_engenharia : trechos do Manual de Engenharia (MAN-01 a MAN-07), os mesmos chunks e ids (CHK_xxx) do FAISS;
--   codigo_sandbox    : funções e classes do repositório sandbox (PagaFacil), para o RAG do Arquiteto e do Gerador.
-- Embeddings: paraphrase-multilingual-MiniLM-L12-v2, 384 dimensões, normalizados (distância de cosseno).

create extension if not exists vector with schema extensions;

create table if not exists public.manual_engenharia (
    id        text primary key,
    content   text not null,
    metadata  jsonb not null default '{}'::jsonb,
    embedding extensions.vector(384) not null
);

create table if not exists public.codigo_sandbox (
    id        text primary key,
    content   text not null,
    metadata  jsonb not null default '{}'::jsonb,
    embedding extensions.vector(384) not null
);

-- HNSW com distância de cosseno; o filtro por metadados usa o índice GIN.
create index if not exists manual_engenharia_embedding_idx on public.manual_engenharia using hnsw (embedding extensions.vector_cosine_ops);
create index if not exists manual_engenharia_metadata_idx on public.manual_engenharia using gin (metadata);
create index if not exists codigo_sandbox_embedding_idx on public.codigo_sandbox using hnsw (embedding extensions.vector_cosine_ops);
create index if not exists codigo_sandbox_metadata_idx on public.codigo_sandbox using gin (metadata);

-- Funções de busca: chamadas por SQL (fabrica_agentica/ferramentas/vetores.py) ou por RPC no PostgREST, com
-- query_embedding e filter; o limite fica com quem chama. similarity = 1 - distância de cosseno; com vetores normalizados, a distância L2 ao quadrado
-- do FAISS é 2 * (1 - similarity), o que mantém as faixas de diagnóstico do rag.py.
create or replace function public.match_manual_engenharia(query_embedding extensions.vector(384), filter jsonb default '{}'::jsonb)
returns table (id text, content text, metadata jsonb, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
    select m.id, m.content, m.metadata, 1 - (m.embedding <=> query_embedding) as similarity
    from public.manual_engenharia m
    where m.metadata @> filter
    order by m.embedding <=> query_embedding;
$$;

create or replace function public.match_codigo_sandbox(query_embedding extensions.vector(384), filter jsonb default '{}'::jsonb)
returns table (id text, content text, metadata jsonb, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
    select c.id, c.content, c.metadata, 1 - (c.embedding <=> query_embedding) as similarity
    from public.codigo_sandbox c
    where c.metadata @> filter
    order by c.embedding <=> query_embedding;
$$;

-- Acesso: os agentes buscam com o papel anon (SET LOCAL ROLE anon, ou a chave anônima no PostgREST): só SELECT,
-- por RLS. A indexação escreve com o papel dono das tabelas. Nenhuma política de escrita para anon ou authenticated.
alter table public.manual_engenharia enable row level security;
alter table public.codigo_sandbox enable row level security;

drop policy if exists "leitura dos agentes" on public.manual_engenharia;
create policy "leitura dos agentes" on public.manual_engenharia for select to anon, authenticated using (true);
drop policy if exists "leitura dos agentes" on public.codigo_sandbox;
create policy "leitura dos agentes" on public.codigo_sandbox for select to anon, authenticated using (true);

revoke insert, update, delete on public.manual_engenharia, public.codigo_sandbox from anon, authenticated;
grant execute on function public.match_manual_engenharia(extensions.vector, jsonb) to anon, authenticated;
grant execute on function public.match_codigo_sandbox(extensions.vector, jsonb) to anon, authenticated;
