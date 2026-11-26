"""Gerenciamento do histórico de mensagens do grafo do Tech Lead (Bloco 1 do enunciado).

Três técnicas, cada uma onde ela faz sentido:

- FILTERING (permanente, no estado): passos intermediários de turnos antigos (AIMessage com
  tool_calls e as ToolMessage correspondentes) são removidos do estado com `RemoveMessage`. Ficam a
  pergunta e a resposta final de cada turno. Os 2 turnos mais recentes ficam inteiros, porque o
  usuário costuma pedir "registre o plano" logo depois de ver o plano, e o plano está numa ToolMessage.
- TRIMMING (só na chamada ao modelo): `trim_messages` corta o início da conversa para caber num
  orçamento de tokens, sempre começando numa mensagem humana, para nunca separar um tool_use do
  tool_result dele.
- MERGING (só na chamada ao modelo): `merge_message_runs` junta mensagens consecutivas do mesmo papel,
  o que acontece quando um turno termina sem resposta final (ex.: aprovação rejeitada). A API da
  Anthropic exige alternância de papéis.
"""

from __future__ import annotations

import os
from typing import Sequence

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    ToolMessage,
    merge_message_runs,
    trim_messages,
)
from langchain_core.messages.utils import count_tokens_approximately

TURNOS_INTEIROS = 2
ORCAMENTO_TOKENS = int(os.getenv("TECH_LEAD_ORCAMENTO_TOKENS", "24000"))


def orcamento_padrao() -> int:
    """Orçamento de contexto do modelo: menor com a LLM local, cuja janela (OLLAMA_NUM_CTX) é menor."""
    if os.getenv("TECH_LEAD_ORCAMENTO_TOKENS"):
        return ORCAMENTO_TOKENS
    from fabrica_agentica.config import provedor

    return int(int(os.getenv("OLLAMA_NUM_CTX", "16384")) * 0.6) if provedor() == "ollama" else ORCAMENTO_TOKENS


def _eh_passo_intermediario(m: BaseMessage) -> bool:
    return isinstance(m, ToolMessage) or (isinstance(m, AIMessage) and bool(m.tool_calls))


def passos_antigos(mensagens: Sequence[BaseMessage], turnos_inteiros: int = TURNOS_INTEIROS) -> list[BaseMessage]:
    """Passos intermediários anteriores aos `turnos_inteiros` turnos mais recentes."""
    humanos = [i for i, m in enumerate(mensagens) if isinstance(m, HumanMessage)]
    if len(humanos) <= turnos_inteiros:
        return []
    corte = humanos[-turnos_inteiros]
    return [m for m in mensagens[:corte] if _eh_passo_intermediario(m)]


def filtrar_passos_antigos(mensagens: Sequence[BaseMessage], turnos_inteiros: int = TURNOS_INTEIROS) -> list[RemoveMessage]:
    """Atualização de estado que remove os passos intermediários antigos (filtering permanente)."""
    return [RemoveMessage(id=m.id) for m in passos_antigos(mensagens, turnos_inteiros) if m.id]


def contexto_para_modelo(mensagens: Sequence[BaseMessage], orcamento_tokens: int | None = None) -> list[BaseMessage]:
    """O que o modelo vê: as mensagens mais recentes que cabem no orçamento (trimming) e sem dois
    papéis iguais seguidos (merging). O estado persistido não muda."""
    if not mensagens:
        return []
    orcamento_tokens = orcamento_tokens or orcamento_padrao()
    aparadas = trim_messages(
        list(mensagens),
        strategy="last",
        token_counter=count_tokens_approximately,
        max_tokens=orcamento_tokens,
        start_on="human",
        include_system=False,
        allow_partial=False,
    )
    if not any(isinstance(m, HumanMessage) for m in aparadas):
        # O turno atual sozinho estoura o orçamento: mantém o turno atual inteiro em vez de mandar
        # um contexto sem a pergunta. O custo é previsível porque o turno tem limite de passos.
        ultimo_humano = max(i for i, m in enumerate(mensagens) if isinstance(m, HumanMessage))
        aparadas = list(mensagens[ultimo_humano:])
    return merge_message_runs(aparadas)


def resumo_do_contexto(mensagens: Sequence[BaseMessage], orcamento_tokens: int = ORCAMENTO_TOKENS) -> dict:
    """Números para a evidência do notebook: mensagens e tokens antes e depois de cada técnica."""
    sem_antigos = [m for m in mensagens if m not in passos_antigos(mensagens)]
    visao = contexto_para_modelo(sem_antigos, orcamento_tokens)
    return {
        "mensagens_no_estado": len(mensagens),
        "tokens_no_estado": count_tokens_approximately(list(mensagens)),
        "mensagens_apos_filtering": len(sem_antigos),
        "tokens_apos_filtering": count_tokens_approximately(sem_antigos),
        "mensagens_para_o_modelo": len(visao),
        "tokens_para_o_modelo": count_tokens_approximately(visao),
    }
