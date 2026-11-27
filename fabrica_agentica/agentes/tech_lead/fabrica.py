"""Uso local da fábrica: o supervisor compilado com checkpointer, para scripts, testes e a interface.

Double-texting (F5.6), na mesma conversa (thread):
- mensagem nova com uma aprovação ou pergunta pendente: RECUSADA, com a explicação (a pessoa responde à pendência
  antes; um texto solto não pode virar aprovação);
- mensagem nova enquanto a conversa está ocupada: ENFILEIRADA (uma trava por thread garante a ordem);
- "cancelar": encerra a demanda respondendo à pendência com a recusa correspondente.
No Agent Server, o mesmo é feito pelo `multitask_strategy` de cada run (reject, enqueue, interrupt, rollback),
verificado em spikes/a2a/double_texting.py.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from collections import defaultdict
from typing import Any, Iterator, Optional

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from fabrica_agentica.agentes.tech_lead.supervisor import construir_supervisor, evento_do_supervisor
from fabrica_agentica.config import DADOS, texto_de
from fabrica_agentica.observabilidade.rastreio import config_supervisor

CAMINHO_CHECKPOINTS_FABRICA = DADOS / "checkpoints_fabrica.db"


COMANDOS_CANCELAR = {"cancelar", "cancelar demanda", "cancela"}
RESPOSTA_DE_CANCELAMENTO = {
    "aprovacao_plano": {"decisao": "rejeitar", "responsavel": "pessoa usuária", "observacoes": "demanda cancelada"},
    "autorizacao_entrega": {"decisao": "rejeitar", "responsavel": "pessoa usuária", "motivo": "demanda cancelada"},
    "escalonamento": {"escolha": "encerrar"},
    "falha_de_agente": {"escolha": "encerrar"},
    "orcamento": {"decisao": "encerrar", "responsavel": "pessoa usuária"},
    "aprovacao_registro": {"decisions": [{"type": "reject", "message": "demanda cancelada"}]},
    "pergunta_de_especialista": "__cancelar__",
}


class Fabrica:
    def __init__(self, transporte: Any = None, checkpointer: Any = None, hierarquico: Optional[bool] = None) -> None:
        self.checkpointer = checkpointer or SqliteSaver(sqlite3.connect(CAMINHO_CHECKPOINTS_FABRICA, check_same_thread=False))
        self.grafo = construir_supervisor(transporte, hierarquico).compile(checkpointer=self.checkpointer)
        self.transporte = getattr(transporte, "nome", None) or os.getenv("FABRICA_TRANSPORTE", "local")
        self._travas: dict[str, threading.Lock] = defaultdict(threading.Lock)

    def pendencia(self, thread_id: str) -> Optional[dict]:
        foto = self.grafo.get_state(self._config(thread_id))
        interrupcoes = [i for tarefa in foto.tasks for i in tarefa.interrupts]
        return interrupcoes[0].value if interrupcoes else None

    def _recusar(self, thread_id: str, pendencia: dict) -> dict:
        estado = dict(self.grafo.get_state(self._config(thread_id)).values)
        resultado = self._resultado(estado, time.perf_counter())
        motivo = (f"Há uma pendência ({pendencia.get('tipo')}) aguardando sua resposta. Responda a ela antes de enviar outra "
                  "mensagem, ou envie \"cancelar\" para encerrar a demanda.")
        return resultado | {"recusado": True, "motivo": motivo, "pendente": pendencia, "resposta": motivo}

    def _config(self, thread_id: str, callbacks: Optional[list] = None) -> dict:
        return config_supervisor(thread_id, self.transporte, callbacks)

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
            "entrada": estado.get("entrada"),  # decisão do Agent Router da entrada (F7.2)
            "saida": estado.get("saida"),
            "duracao_s": round(time.perf_counter() - inicio, 2),
        }

    def enviar(self, mensagem: str, thread_id: str, callbacks: Optional[list] = None) -> dict:
        with self._travas[thread_id]:  # enqueue: mensagens da mesma conversa são processadas em ordem
            pendencia = self.pendencia(thread_id)
            if mensagem.strip().lower() in COMANDOS_CANCELAR:
                if not pendencia:
                    return {"resposta": "Não há demanda em andamento para cancelar.", "pendente": None, "recusado": False}
                return self._retomar(thread_id, RESPOSTA_DE_CANCELAMENTO.get(pendencia.get("tipo"), "__cancelar__"), callbacks)
            if pendencia:  # reject: um texto solto não pode virar aprovação
                return self._recusar(thread_id, pendencia)
            inicio = time.perf_counter()
            estado = self.grafo.invoke({"messages": [HumanMessage(content=mensagem)]}, config=self._config(thread_id, callbacks), version="v1")
            return self._resultado(estado, inicio)

    def _retomar(self, thread_id: str, resposta: Any, callbacks: Optional[list]) -> dict:
        inicio = time.perf_counter()
        estado = self.grafo.invoke(Command(resume=resposta), config=self._config(thread_id, callbacks), version="v1")
        return self._resultado(estado, inicio)

    def responder(self, thread_id: str, resposta: Any, callbacks: Optional[list] = None) -> dict:
        """Retoma o supervisor pausado (pergunta de especialista ou aprovação) com a resposta da pessoa."""
        with self._travas[thread_id]:
            return self._retomar(thread_id, resposta, callbacks)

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
