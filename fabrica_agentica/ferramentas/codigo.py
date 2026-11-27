"""RAG do código do repositório sandbox (F6.2), para o Arquiteto e o Gerador.

O código da main do espelho local é quebrado em trechos com significado: cada função ou classe de nível superior
vira um trecho (com arquivo, símbolo e linhas), o cabeçalho de cada módulo (docstring e imports) vira outro, e os
arquivos de texto pequenos (README, pyproject, inventário) entram inteiros. A busca semântica responde perguntas como
"onde fica a regra de valor da cobrança?" sem que o agente precise ler o repositório arquivo por arquivo.

Backends: Supabase (coleção `codigo_sandbox`, indexada por scripts/indexar_supabase.py) com RAG_BACKEND=supabase;
senão, um índice FAISS em memória montado na hora a partir do espelho, com cache pelo commit da main.
"""

from __future__ import annotations

import ast
import hashlib
import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

from langchain_core.documents import Document

from fabrica_agentica.config import criar_embeddings
from fabrica_agentica.ferramentas import vetores
from fabrica_agentica.ferramentas.repositorio import _git, espelho

log = logging.getLogger(__name__)

EXTENSOES_TEXTO = {".md", ".toml", ".txt", ".cfg", ".ini", ".yml", ".yaml"}
IGNORADOS = {"uv.lock"}
LIMITE_TEXTO = 2500


def commit_main() -> str:
    return _git("rev-parse", "main", git_dir=espelho()).strip()


def _trechos_python(arquivo: str, fonte: str) -> list[Document]:
    try:
        arvore = ast.parse(fonte)
    except SyntaxError:
        return [_documento(arquivo, "modulo", "modulo", 1, fonte.count("\n") + 1, fonte[:LIMITE_TEXTO])]
    linhas = fonte.splitlines()
    trechos: list[Document] = []
    corpo = [n for n in arvore.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    fim_cabecalho = (corpo[0].lineno - 1 - len(corpo[0].decorator_list)) if corpo else len(linhas)
    cabecalho = "\n".join(linhas[:fim_cabecalho]).strip()
    if cabecalho:
        trechos.append(_documento(arquivo, "modulo", "modulo", 1, fim_cabecalho, cabecalho[:LIMITE_TEXTO]))
    for no in corpo:
        inicio = min([no.lineno, *(d.lineno for d in no.decorator_list)])
        texto = "\n".join(linhas[inicio - 1:no.end_lineno])
        tipo = "classe" if isinstance(no, ast.ClassDef) else "funcao"
        trechos.append(_documento(arquivo, no.name, tipo, inicio, no.end_lineno or inicio, texto[:LIMITE_TEXTO]))
    return trechos


def _documento(arquivo: str, simbolo: str, tipo: str, inicio: int, fim: int, texto: str) -> Document:
    metadados = {"arquivo": arquivo, "simbolo": simbolo, "tipo": tipo, "linha_inicio": inicio, "linha_fim": fim,
                 "projeto": arquivo.split("/")[0] if "/" in arquivo else "raiz",
                 "hash": hashlib.sha256(texto.encode()).hexdigest()[:16]}
    # o cabeçalho dá ao embedding o contexto que o trecho sozinho não tem (arquivo e símbolo)
    return Document(page_content=f"# {arquivo} · {tipo} {simbolo} (linhas {inicio}-{fim})\n{texto}", metadata=metadados)


def trechos_do_repositorio() -> list[Document]:
    arquivos = _git("ls-tree", "-r", "--name-only", "main", git_dir=espelho()).splitlines()
    commit = commit_main()
    documentos: list[Document] = []
    for arquivo in arquivos:
        sufixo = Path(arquivo).suffix
        if Path(arquivo).name in IGNORADOS or (sufixo != ".py" and sufixo not in EXTENSOES_TEXTO):
            continue
        fonte = _git("show", f"main:{arquivo}", git_dir=espelho())
        if sufixo == ".py":
            documentos += _trechos_python(arquivo, fonte)
        elif fonte.strip():
            documentos.append(_documento(arquivo, Path(arquivo).name, "texto", 1, fonte.count("\n") + 1, fonte[:LIMITE_TEXTO]))
    for doc in documentos:
        doc.metadata["commit"] = commit
        doc.metadata["id"] = f"{doc.metadata['arquivo']}::{doc.metadata['simbolo']}"
    return documentos


@lru_cache(maxsize=2)
def _indice_em_memoria(commit: str):
    from langchain_community.vectorstores import FAISS

    return FAISS.from_documents(trechos_do_repositorio(), criar_embeddings())


def buscar(consulta: str, k: int = 4, projeto: Optional[str] = None) -> list[dict]:
    filtro = {"projeto": projeto.lower()} if projeto else None
    achados, origem = None, "faiss (memória)"
    if vetores.backend() == "supabase":
        try:
            achados, origem = vetores.buscar("codigo_sandbox", consulta, k=k, filtro=filtro), "supabase"
        except Exception as erro:  # Supabase fora do ar: índice em memória, com o aviso no resultado
            log.warning("Supabase indisponível (%s); busca no índice em memória.", erro)
            origem = "faiss (memória; fallback: supabase indisponível)"
    if achados is None:
        achados = _indice_em_memoria(commit_main()).similarity_search_with_score(consulta, k=k, filter=filtro, fetch_k=40)
    return [{"arquivo": d.metadata.get("arquivo"), "simbolo": d.metadata.get("simbolo"), "tipo": d.metadata.get("tipo"),
             "linhas": f"{d.metadata.get('linha_inicio')}-{d.metadata.get('linha_fim')}", "distancia_l2": round(float(dist), 3),
             "backend": origem, "trecho": d.page_content[:1200]} for d, dist in achados]
