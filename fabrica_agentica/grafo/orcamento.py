"""Guardrail de orçamento por demanda (F5.8): tokens e tempo somados de todos os agentes.

O Tech Lead confere o gasto a cada volta do roteador. Ao passar do limite, a demanda para e a pessoa decide
(interrupt): ampliar o orçamento ou encerrar. Nenhum agente amplia o próprio orçamento.

Limites (por demanda): ORCAMENTO_TOKENS_DEMANDA (padrão 600 mil) e ORCAMENTO_TEMPO_DEMANDA_S (padrão 3600 s).
Os tokens vêm do `usage_metadata` do modelo; quando o provedor não informa (modo demo), são estimados por
caracteres/4 e marcados como estimados.
"""

from __future__ import annotations

import os
from typing import Iterable, Optional


def limites_padrao() -> dict:
    return {"tokens": int(os.getenv("ORCAMENTO_TOKENS_DEMANDA", "600000")),
            "tempo_s": float(os.getenv("ORCAMENTO_TEMPO_DEMANDA_S", "3600"))}


def gasto(custos: Iterable[dict]) -> dict:
    # a entrada de um coordenador de célula (F7.5) registra o tempo de parede da célula; o gasto real são os custos
    # dos membros, que a célula devolve e o Tech Lead grava: somar os dois contaria tudo duas vezes
    custos = [c for c in custos if not c.get("coordenador")]
    return {"tokens": sum(int(c.get("tokens") or 0) for c in custos),
            "tempo_s": round(sum(float(c.get("duracao_s") or 0) for c in custos), 2),
            "tokens_estimados": any(c.get("tokens_estimados") for c in custos)}


def estouro(atual: dict, limites: dict) -> Optional[str]:
    """Motivo do estouro, ou None se o gasto está dentro do orçamento."""
    if atual["tokens"] > limites["tokens"]:
        return f"tokens: {atual['tokens']} de {limites['tokens']}" + (" (estimados)" if atual.get("tokens_estimados") else "")
    if atual["tempo_s"] > limites["tempo_s"]:
        return f"tempo: {atual['tempo_s']} s de {limites['tempo_s']} s"
    return None


def ampliado(atual: dict, limites: dict) -> dict:
    """Novo orçamento depois que a pessoa autoriza ampliar: dobra cada dimensão até cobrir o gasto com folga."""
    novo = dict(limites)
    for chave in ("tokens", "tempo_s"):
        while novo[chave] <= atual[chave]:
            novo[chave] *= 2
    return novo
