"""Grafo genérico de um especialista autônomo da fábrica.

    START -> receber_tarefa -> [nós de preparo] -> raciocinar --tools_condition--> ferramentas -> raciocinar
                                                        |
                                                        +-- (fim do raciocínio ou limite de rodadas) --> entregar -> [pós-entrega] -> END

- `receber_tarefa`: transforma a DataPart `tarefa` numa mensagem para o modelo.
- nós de preparo (opcionais): ex. pedir um dado que falta com interrupt() (vira "input-required" no A2A)
  ou preparar o workspace do Gerador.
- `raciocinar` + `ferramentas`: o ciclo ReAct do próprio especialista, com as ferramentas dele.
- `entregar`: saída estruturada (Pydantic) no esquema do agente. O JSON vai no texto da última
  AIMessage (o artefato A2A) e na chave `resultado`.

Cada especialista tem prompt, ferramentas, modelo e memória (thread) próprios: o supervisor só conhece
o Agent Card e o contrato (agentes/base/contrato.py).
"""

from __future__ import annotations

import json
import uuid
from typing import Callable, Optional, Sequence

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel

from fabrica_agentica.agentes.base.cartao import CartaoAgente
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.tech_lead import historico
from fabrica_agentica.config import criar_llm

INSTRUCAO_ENTREGA = (
    "Produza agora o artefato final da tarefa no esquema pedido, usando só o que foi apurado nas ferramentas e "
    "nos dados da tarefa. Não invente números, versões ou normas. Português do Brasil."
)


def _no_receber_tarefa(estado: EstadoEspecialista) -> dict:
    tarefa = estado.get("tarefa")
    if not tarefa:
        return {}
    texto = json.dumps(tarefa, ensure_ascii=False, default=str, sort_keys=True)
    # id estável: reenviar a mesma tarefa não duplica a mensagem (add_messages substitui pelo id)
    return {"messages": [HumanMessage(content=f"DADOS DA TAREFA (JSON, contrato A2A):\n{texto}", id=f"tarefa-{uuid.uuid5(uuid.NAMESPACE_OID, texto)}")]}


def _rodadas_desde_a_tarefa(mensagens: Sequence) -> int:
    inicio = max((i for i, m in enumerate(mensagens) if isinstance(m, HumanMessage)), default=0)
    return sum(1 for m in mensagens[inicio:] if isinstance(m, AIMessage) and m.tool_calls)


def _contexto_seguro(mensagens: Sequence) -> list:
    """Contexto para a entrega: sem um tool_use pendente no fim (a API exige tool_result depois dele)."""
    contexto = historico.contexto_para_modelo(mensagens)
    while contexto and isinstance(contexto[-1], AIMessage) and contexto[-1].tool_calls:
        contexto.pop()
    return contexto


def construir_especialista(
    cartao: CartaoAgente,
    sistema: str,
    ferramentas: list,
    esquema_saida: type[BaseModel],
    nos_preparo: Sequence[tuple[str, Callable]] = (),
    pos_entrega: Optional[Callable] = None,
) -> StateGraph:
    def raciocinar(estado: EstadoEspecialista) -> dict:
        modelo = criar_llm(cartao.papel_modelo).bind_tools(ferramentas)
        resposta = modelo.invoke([SystemMessage(content=sistema), *historico.contexto_para_modelo(estado["messages"])])
        return {"messages": [resposta]}

    def rota_apos_raciocinar(estado: EstadoEspecialista) -> str:
        limite = int((estado.get("tarefa") or {}).get("limite_iteracoes", 12))
        if _rodadas_desde_a_tarefa(estado["messages"]) > limite:
            return "entregar"  # guardrail: limite de rodadas de ferramentas por tarefa
        return "ferramentas" if tools_condition(estado) == "tools" else "entregar"

    def entregar(estado: EstadoEspecialista) -> dict:
        estruturador = criar_llm(cartao.papel_modelo).with_structured_output(esquema_saida, method="json_schema")
        artefato = estruturador.invoke([SystemMessage(content=sistema), *_contexto_seguro(estado["messages"]), HumanMessage(content=INSTRUCAO_ENTREGA)])
        dados = artefato.model_dump(mode="json") if isinstance(artefato, BaseModel) else dict(artefato)
        return {"resultado": dados, "messages": [AIMessage(content=json.dumps(dados, ensure_ascii=False))]}

    g = StateGraph(EstadoEspecialista)
    g.add_node("receber_tarefa", _no_receber_tarefa)
    anterior = "receber_tarefa"
    g.add_edge(START, anterior)
    for nome, no in nos_preparo:
        g.add_node(nome, no)
        g.add_edge(anterior, nome)
        anterior = nome

    g.add_node("entregar", entregar)
    if ferramentas:
        g.add_node("raciocinar", raciocinar)
        g.add_node("ferramentas", ToolNode(ferramentas))
        g.add_edge(anterior, "raciocinar")
        g.add_conditional_edges("raciocinar", rota_apos_raciocinar, ["ferramentas", "entregar"])
        g.add_edge("ferramentas", "raciocinar")
    else:
        g.add_edge(anterior, "entregar")

    if pos_entrega is not None:
        g.add_node("pos_entrega", pos_entrega)
        g.add_edge("entregar", "pos_entrega")
        g.add_edge("pos_entrega", END)
    else:
        g.add_edge("entregar", END)
    return g


def ultimo_resultado_de_ferramenta(mensagens: Sequence, nome: str) -> Optional[dict]:
    """Última saída JSON de uma ferramenta na conversa (usado pelas heurísticas do modo demo)."""
    for m in reversed(mensagens):
        if isinstance(m, ToolMessage) and m.name == nome:
            try:
                return json.loads(m.content)
            except (TypeError, ValueError):
                return None
    return None
