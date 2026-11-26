"""Uso local da fábrica: o supervisor compilado com checkpointer, para scripts, testes e a interface."""

from __future__ import annotations

import sqlite3
import time
from typing import Any, Optional

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from fabrica_agentica.agentes.tech_lead.supervisor import construir_supervisor
from fabrica_agentica.config import DADOS, texto_de

CAMINHO_CHECKPOINTS_FABRICA = DADOS / "checkpoints_fabrica.db"


class Fabrica:
    def __init__(self, transporte: Any = None, checkpointer: Any = None) -> None:
        self.checkpointer = checkpointer or SqliteSaver(sqlite3.connect(CAMINHO_CHECKPOINTS_FABRICA, check_same_thread=False))
        self.grafo = construir_supervisor(transporte).compile(checkpointer=self.checkpointer)

    @staticmethod
    def _config(thread_id: str, callbacks: Optional[list] = None) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 80, "callbacks": callbacks or []}

    def estado(self, thread_id: str) -> dict:
        return self.grafo.get_state(self._config(thread_id)).values

    def _resultado(self, estado: dict, inicio: float) -> dict:
        interrupcao = estado.get("__interrupt__")
        ultima = estado["messages"][-1] if estado.get("messages") else None
        quadro = estado.get("quadro")
        return {
            "resposta": "" if interrupcao else (texto_de(ultima) if isinstance(ultima, AIMessage) else ""),
            "pendente": interrupcao[0].value if interrupcao else None,
            "quadro": quadro,
            "rotas": [r for r in estado.get("rotas") or [] if r.get("demanda_id") == estado.get("demanda_id")],
            "demanda_id": estado.get("demanda_id"),
            "duracao_s": round(time.perf_counter() - inicio, 2),
        }

    def enviar(self, mensagem: str, thread_id: str, callbacks: Optional[list] = None) -> dict:
        inicio = time.perf_counter()
        estado = self.grafo.invoke({"messages": [HumanMessage(content=mensagem)]}, config=self._config(thread_id, callbacks), version="v1")
        return self._resultado(estado, inicio)

    def responder(self, thread_id: str, resposta: Any, callbacks: Optional[list] = None) -> dict:
        """Retoma o supervisor pausado (pergunta de especialista ou aprovação) com a resposta da pessoa."""
        inicio = time.perf_counter()
        estado = self.grafo.invoke(Command(resume=resposta), config=self._config(thread_id, callbacks), version="v1")
        return self._resultado(estado, inicio)
