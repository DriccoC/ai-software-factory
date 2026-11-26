"""Spike F1.6: dois grafos determinísticos (sem LLM) para testar o A2A nativo do Agent Server.

- `eco`: devolve, em JSON, exatamente o que o grafo recebeu (para ver como TextPart e DataPart chegam).
- `pergunta`: pausa com interrupt() pedindo um dado (para ver se o A2A expõe "input-required") e, ao
  ser retomado, responde com o dado recebido.
"""

from __future__ import annotations

import json
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt
from typing_extensions import NotRequired


class Estado(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    tarefa: NotRequired[dict]  # uma DataPart A2A vira chave de entrada do grafo


def _eco(estado: Estado) -> dict:
    ultima = estado["messages"][-1]
    recebido = {"tipo": ultima.type, "content": ultima.content, "tarefa": estado.get("tarefa")}
    return {"messages": [AIMessage(content=json.dumps({"agente": "eco", "recebido": recebido}, ensure_ascii=False, default=str))]}


def _pergunta(estado: Estado) -> dict:
    resposta = interrupt({"pergunta": "Qual é o projeto: Portal, PagaFacil ou AppCampo?"})
    return {"messages": [AIMessage(content=f"Projeto recebido: {resposta}")]}


def _grafo(no) -> StateGraph:
    g = StateGraph(Estado)
    g.add_node("no", no)
    g.add_edge(START, "no")
    g.add_edge("no", END)
    return g.compile()


def _lento(estado: Estado) -> dict:
    import time

    time.sleep(5)  # simula um supervisor trabalhando (para testar double-texting)
    return {"messages": [AIMessage(content=f"processado: {estado['messages'][-1].content}")]}


eco = _grafo(_eco)
pergunta = _grafo(_pergunta)
lento = _grafo(_lento)
