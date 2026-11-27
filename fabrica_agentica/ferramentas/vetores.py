"""Vector store de produção (F6.2): Supabase com PGVector, no lugar do índice FAISS local.

Backends (variável RAG_BACKEND):
- "faiss" (padrão): o índice local da etapa 1 (dados/indice_faiss). Serve aos testes, ao modo demonstração e a
  quem não tem Docker, sem mudar nada no comportamento.
- "supabase": as coleções `manual_engenharia` e `codigo_sandbox` no Postgres do Supabase, com a extensão PGVector
  e as funções de busca `match_<coleção>` (migração em supabase/migrations).

Conexão: direto no Postgres do Supabase, como faz o cliente Python de vetores do próprio Supabase (vecs), pela URL
em SUPABASE_DB_URL ou, no Supabase local, pela `DB_URL` de `supabase status` (nada fica gravado em arquivo).
Privilégio mínimo: a busca roda com `SET LOCAL ROLE anon`, então vale o RLS da migração (só SELECT); só a
indexação (scripts/indexar_supabase.py) escreve, com o papel dono das tabelas.

A distância devolvida é a mesma do FAISS (L2 ao quadrado entre vetores normalizados): com a similaridade de cosseno
s do PGVector, L2² = 2 · (1 − s). Assim as faixas de diagnóstico do rag.py valem para os dois backends.
"""

from __future__ import annotations

import json
import os
import subprocess
from functools import lru_cache
from typing import Iterable, Optional

from langchain_core.documents import Document

from fabrica_agentica.config import RAIZ, criar_embeddings

COLECOES = ("manual_engenharia", "codigo_sandbox")


def backend() -> str:
    escolhido = os.getenv("RAG_BACKEND", "faiss").strip().lower()
    return escolhido if escolhido in {"faiss", "supabase"} else "faiss"


@lru_cache(maxsize=1)
def _status_local() -> dict:
    """Saída de `supabase status -o json` (Supabase local). Vazio se o CLI ou os contêineres não estiverem de pé."""
    try:
        feito = subprocess.run(["supabase", "status", "-o", "json"], cwd=RAIZ, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    texto = feito.stdout[feito.stdout.find("{"):] if "{" in feito.stdout else ""
    try:
        return json.loads(texto) if feito.returncode == 0 and texto else {}
    except ValueError:
        return {}


def url_banco() -> str:
    url = os.getenv("SUPABASE_DB_URL", "").strip() or _status_local().get("DB_URL", "")
    if not url:
        raise RuntimeError("Supabase indisponível: defina SUPABASE_DB_URL ou suba o local com `supabase start`.")
    return url


def conectar():
    import psycopg

    return psycopg.connect(url_banco(), connect_timeout=10)


def _colecao(nome: str) -> str:
    if nome not in COLECOES:
        raise ValueError(f"Coleção desconhecida: {nome}")
    return nome


def _vetor(valores: Iterable[float]) -> str:
    return "[" + ",".join(f"{v:.7f}" for v in valores) + "]"


def distancia_l2(similaridade: float) -> float:
    return round(max(0.0, 2.0 * (1.0 - float(similaridade))), 3)


def buscar(colecao: str, consulta: str, k: int = 4, filtro: Optional[dict] = None) -> list[tuple[Document, float]]:
    """(Document, distância L2²) mais próximos, em ordem crescente de distância."""
    vetor = _vetor(criar_embeddings().embed_query(consulta))
    with conectar() as conexao, conexao.transaction():
        conexao.execute("set local role anon")  # a busca não escreve: vale o RLS de leitura da migração
        linhas = conexao.execute(
            f"select id, content, metadata, similarity from public.match_{_colecao(colecao)}(%s::extensions.vector, %s::jsonb) limit %s",
            (vetor, json.dumps(filtro or {}), k)).fetchall()
    return [(Document(page_content=conteudo, metadata=metadados | {"id": id_}), distancia_l2(sim)) for id_, conteudo, metadados, sim in linhas]


def gravar(colecao: str, documentos: list[Document], ids: list[str], substituir: bool = False) -> int:
    """Upsert dos documentos (com embeddings em lote). `substituir` apaga da coleção o que não estiver em `ids`."""
    tabela = _colecao(colecao)
    vetores = criar_embeddings().embed_documents([d.page_content for d in documentos])
    linhas = [(i, d.page_content, json.dumps(d.metadata, ensure_ascii=False), _vetor(v)) for i, d, v in zip(ids, documentos, vetores)]
    with conectar() as conexao, conexao.transaction():
        with conexao.cursor() as cursor:
            cursor.executemany(
                f"insert into public.{tabela} (id, content, metadata, embedding) values (%s, %s, %s::jsonb, %s::extensions.vector) "
                "on conflict (id) do update set content = excluded.content, metadata = excluded.metadata, embedding = excluded.embedding",
                linhas)
        if substituir:
            conexao.execute(f"delete from public.{tabela} where not (id = any(%s))", (ids,))
    return len(linhas)


def contar(colecao: str) -> int:
    with conectar() as conexao:
        return conexao.execute(f"select count(*) from public.{_colecao(colecao)}").fetchone()[0]
