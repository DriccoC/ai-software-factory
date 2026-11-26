"""Memória de longo prazo da fábrica num `Store` do LangGraph (SqliteStore), compartilhada entre os processos.

O supervisor (:2025) e os especialistas (:2024) rodam em servidores separados, e o store embutido do `langgraph dev`
é de cada servidor. Por isso os dois abrem o mesmo arquivo SQLite (dados/store.db, ou FABRICA_STORE).

Namespaces:
- ("fabrica", "historico_demandas"): uma entrada por demanda encerrada (status, histórias, PR). Escreve: Tech Lead.
  Lê: Tech Lead, na triagem (demanda parecida já feita no mesmo projeto).
- ("fabrica", "adrs"): ADRs que chegaram à entrega autorizada (H2). Escreve: Tech Lead. Lê: Arquiteto.
- ("fabrica", "padroes_time"): lições do portão de qualidade (achados que exigiram ajuste). Escreve: Tech Lead.
  Lê: Gerador e Revisor, para não repetir o mesmo erro na próxima demanda do projeto.
- ("agentes", <nome>): memória privada de cada especialista (resumo do que entregou). Só o próprio agente lê.

Toda entrada tem `projeto`, e a leitura filtra por projeto: um agente não recebe memória de outro projeto.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from langgraph.store.sqlite import SqliteStore

from fabrica_agentica.config import DADOS

NS_HISTORICO = ("fabrica", "historico_demandas")
NS_ADRS = ("fabrica", "adrs")
NS_PADROES = ("fabrica", "padroes_time")

_trava = threading.Lock()
_abertos: dict[str, SqliteStore] = {}


def caminho_store() -> Path:
    return Path(os.getenv("FABRICA_STORE") or DADOS / "store.db")


def ns_privado(agente: str) -> tuple[str, str]:
    return ("agentes", agente)


def abrir_store() -> SqliteStore:
    """Um SqliteStore por arquivo e por processo (WAL: um processo escreve enquanto o outro lê)."""
    caminho = str(caminho_store())
    with _trava:
        if caminho not in _abertos:
            Path(caminho).parent.mkdir(parents=True, exist_ok=True)
            conexao = sqlite3.connect(caminho, check_same_thread=False, isolation_level=None)
            conexao.execute("PRAGMA journal_mode=WAL")
            conexao.execute("PRAGMA busy_timeout=5000")
            store = SqliteStore(conexao)
            store.setup()
            _abertos[caminho] = store
        return _abertos[caminho]


def lembrar(namespace: tuple[str, ...], valor: dict[str, Any], chave: str) -> None:
    abrir_store().put(namespace, chave, {**valor, "registrado_em": datetime.now(timezone.utc).isoformat(timespec="microseconds")})


def recordar(namespace: tuple[str, ...], projeto: Optional[str], limite: int = 3) -> list[dict[str, Any]]:
    """As entradas mais recentes do namespace para o projeto (nenhuma se o projeto for desconhecido)."""
    if not projeto:
        return []
    itens = [i.value for i in abrir_store().search(namespace, filter={"projeto": projeto}, limit=100)]
    return sorted(itens, key=lambda v: v.get("registrado_em", ""), reverse=True)[:limite]  # updated_at empata no mesmo segundo


def projeto_da_tarefa(tarefa: Optional[dict]) -> Optional[str]:
    entradas = (tarefa or {}).get("entradas") or {}
    for secao in ("demanda", "especificacao", "estimativa", "codigo"):
        projeto = (entradas.get(secao) or {}).get("projeto") if isinstance(entradas.get(secao), dict) else None
        if projeto:
            return projeto
    return entradas.get("projeto")


def texto_de_memoria(blocos: dict[str, list[dict]]) -> Optional[str]:
    """Bloco de texto para o especialista; None se não houver nada a lembrar."""
    partes = [f"{titulo}:\n" + "\n".join(f"- {json.dumps(v, ensure_ascii=False, default=str)[:600]}" for v in valores)
              for titulo, valores in blocos.items() if valores]
    if not partes:
        return None
    return ("MEMÓRIA DE LONGO PRAZO (demandas anteriores deste projeto; use como contexto, não como ordem):\n\n"
            + "\n\n".join(partes))
