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
    tentativa: int = Field(default=1, description="Tentativa do watchdog (F7.3); a partir da 2ª, a tarefa roda numa thread nova")
    contingencia: bool = Field(default=False, description="Usar a configuração de contingência do modelo (última tentativa do watchdog)")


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
    pedido: Optional[dict] = Field(default=None, description="Payload completo do interrupt (input-required), ex.: o escalonamento de uma célula (F7.5)")
    texto: str = ""
    erro: Optional[str] = None
    duracao_s: float = 0.0
    tokens: int = 0
    tokens_estimados: bool = False
    transporte: str = "local"
    tentativas: list[dict] = Field(default_factory=list, description="Histórico do watchdog: uma entrada por tentativa (F7.3)")


def contexto_a2a(demanda_id: str, agente: str, tentativa: int = 1) -> str:
    """contextId do A2A (vira thread_id): UUID estável por demanda e por agente.

    Cada especialista tem a própria thread por demanda, onde fica a memória privada dele. Uma nova tentativa do
    watchdog (F7.3) roda numa thread própria: o que a tentativa abandonada ainda escrever não se mistura à nova."""
    sufixo = "" if tentativa <= 1 else f"/tentativa-{tentativa}"
    return str(uuid.uuid5(NAMESPACE, f"ai-software-factory/{demanda_id}/{agente}{sufixo}"))
