"""Contrato entre o supervisor e os especialistas.

Pelo A2A, o supervisor manda duas partes na mensagem:
- uma TextPart com a instrução (vira a HumanMessage do especialista);
- uma DataPart `{"tarefa": {...}}`, que o Agent Server entrega como a chave `tarefa` do estado.

O especialista devolve o artefato final como JSON no texto da última AIMessage (o artefato A2A da
tarefa) e também na chave `resultado` do estado. No transporte local é exatamente o mesmo formato.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal, Optional, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from typing_extensions import NotRequired

NAMESPACE = uuid.NAMESPACE_URL


class TarefaA2A(BaseModel):
    demanda_id: str = Field(description="Identificador da demanda na fábrica")
    skill: str = Field(description="Skill do Agent Card que o supervisor está acionando")
    entradas: dict[str, Any] = Field(default_factory=dict, description="Fatia do quadro que o contrato do agente permite ler, mais parâmetros")
    limite_iteracoes: int = Field(default=12, description="Máximo de rodadas de ferramentas")


class EstadoEspecialista(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    tarefa: NotRequired[dict]
    resultado: NotRequired[dict]
    uso: NotRequired[dict]  # tokens da última tarefa (para o orçamento da demanda)


class RespostaAgente(BaseModel):
    """O que o supervisor recebe de um especialista, qualquer que seja o transporte."""

    agente: str
    estado: Literal["completed", "input-required", "failed"]
    context_id: str
    task_id: Optional[str] = None
    artefato: Optional[dict] = None
    pergunta: Optional[str] = None
    texto: str = ""
    erro: Optional[str] = None
    duracao_s: float = 0.0
    tokens: int = 0
    tokens_estimados: bool = False
    transporte: str = "local"


def contexto_a2a(demanda_id: str, agente: str) -> str:
    """contextId do A2A (vira thread_id): UUID estável por demanda e por agente.

    Cada especialista tem a própria thread por demanda, onde fica a memória privada dele."""
    return str(uuid.uuid5(NAMESPACE, f"ai-software-factory/{demanda_id}/{agente}"))
