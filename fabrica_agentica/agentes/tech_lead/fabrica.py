"""Uso local da fábrica: o supervisor compilado com checkpointer, para scripts, testes e a interface."""

from __future__ import annotations

import sqlite3
import time
from typing import Any, Iterator, Optional

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from fabrica_agentica.agentes.tech_lead.supervisor import construir_supervisor, evento_do_supervisor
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
            "saida": estado.get("saida"),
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

    def transmitir(self, thread_id: str, mensagem: Optional[str] = None, resposta: Any = None,
                   callbacks: Optional[list] = None) -> Iterator[tuple[str, dict]]:
        """Executa em streaming: gera ("supervisor", evento) e ("especialista", evento) enquanto trabalha e,
        no fim, ("fim", resultado). Com `mensagem`, começa um turno; sem ela, retoma com `resposta`."""
        inicio = time.perf_counter()
        config = self._config(thread_id, callbacks)
        entrada = {"messages": [HumanMessage(content=mensagem)]} if mensagem is not None else Command(resume=resposta)
        for modo, parte in self.grafo.stream(entrada, config=config, stream_mode=["updates", "custom"]):
            if modo == "custom":
                yield "especialista", parte
                continue
            for no, atualizacao in parte.items():
                evento = evento_do_supervisor(no, atualizacao) if no != "__interrupt__" else None
                if evento:
                    yield "supervisor", evento
        foto = self.grafo.get_state(config)
        estado = dict(foto.values)
        interrupcoes = [i for tarefa in foto.tasks for i in tarefa.interrupts]
        if interrupcoes:
            estado["__interrupt__"] = interrupcoes
        yield "fim", self._resultado(estado, inicio)
