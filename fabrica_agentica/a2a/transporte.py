"""Como o supervisor fala com os especialistas: subgrafo local ou A2A, com a mesma interface.

- `TransporteLocal`: o especialista roda como subgrafo no mesmo processo, com checkpointer e thread
  próprios (a memória privada dele). Atende ao "supervisor com subgraphs" do enunciado, aos testes e ao
  modo demonstração.
- `TransporteA2A`: o especialista é um assistant do LangGraph Agent Server e recebe a tarefa por A2A
  (JSON-RPC `message/send`): TextPart com a instrução e DataPart `{"tarefa": ...}`. O `contextId` é o UUID
  da demanda para aquele agente; `input-required` vem de um interrupt() do especialista e é retomado
  com a DataPart `{"resume": ...}` e o mesmo taskId.

Os dois devolvem `RespostaAgente` (agentes/base/contrato.py). `criar_transporte()` escolhe pelo ambiente:
FABRICA_TRANSPORTE=local (padrão) ou a2a, com FABRICA_A2A_URL (padrão http://127.0.0.1:2024).
"""

from __future__ import annotations

import importlib
import json
import os
import sqlite3
import time
import uuid
from typing import Any, Callable, Optional

import httpx
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from fabrica_agentica.agentes.base.contrato import RespostaAgente, TarefaA2A, contexto_a2a
from fabrica_agentica.config import DADOS
from fabrica_agentica.observabilidade.rastreio import config_especialista

ESPECIALISTAS = ["requisitos", "arquiteto", "estimador", "gerador", "revisor", "qa", "seguranca", "documentacao", "avaliador_auditor", "entrega"]
COORDENADORES = ["lider_planejamento", "lider_engenharia"]  # versão hierárquica (F7.5): células que coordenam especialistas
CAMINHO_CHECKPOINTS_AGENTES = DADOS / "checkpoints_agentes.db"


def modulo_do_agente(agente: str):
    if agente not in ESPECIALISTAS and agente not in COORDENADORES:
        raise ValueError(f"Agente desconhecido: {agente}")
    return importlib.import_module(f"fabrica_agentica.agentes.{agente}.agente")


class TransporteLocal:
    nome = "local"

    def __init__(self, checkpointer: Any = None) -> None:
        self.checkpointer = checkpointer or SqliteSaver(sqlite3.connect(CAMINHO_CHECKPOINTS_AGENTES, check_same_thread=False))
        self._grafos: dict[str, Any] = {}

    def _grafo(self, agente: str):
        if agente not in self._grafos:
            modulo = modulo_do_agente(agente)
            # um coordenador chama os membros da célula pelo mesmo transporte (e o mesmo checkpointer) de quem o chamou
            construido = modulo.construir(transporte=self) if agente in COORDENADORES else modulo.construir()
            self._grafos[agente] = construido.compile(checkpointer=self.checkpointer)
        return self._grafos[agente]

    @staticmethod
    def _config(agente: str, context_id: str, callbacks: Optional[list], tarefa: Any = None) -> dict:
        # sem callbacks explícitos, o subgrafo herda os do nó do supervisor: o trace do especialista fica aninhado
        return config_especialista(agente, context_id, tarefa, callbacks)

    def _converter(self, agente: str, context_id: str, estado: dict, inicio: float) -> RespostaAgente:
        base = {"agente": agente, "context_id": context_id, "task_id": context_id, "duracao_s": round(time.perf_counter() - inicio, 2), "transporte": self.nome}
        if estado.get("__interrupt__"):
            valor = estado["__interrupt__"][0].value
            pergunta = valor.get("pergunta") if isinstance(valor, dict) else str(valor)
            return RespostaAgente(estado="input-required", pergunta=pergunta, pedido=valor if isinstance(valor, dict) else None, **base)
        if estado.get("resultado"):
            uso = estado.get("uso") or {}
            return RespostaAgente(estado="completed", artefato=estado["resultado"], texto=json.dumps(estado["resultado"], ensure_ascii=False)[:2000],
                                  tokens=int(uso.get("tokens") or 0), tokens_estimados=bool(uso.get("estimado")), **base)
        return RespostaAgente(estado="failed", erro="O especialista terminou sem artefato.", **base)

    def _executar(self, agente: str, entrada: Any, context_id: str, callbacks: Optional[list], ao_evento: Optional[Callable],
                  tarefa: Any = None) -> dict:
        """Roda o subgrafo em modo stream ("updates") e repassa cada passo a `ao_evento`."""
        grafo, config = self._grafo(agente), self._config(agente, context_id, callbacks, tarefa)
        for parte in grafo.stream(entrada, config=config, stream_mode="updates"):
            for no, atualizacao in parte.items():
                if ao_evento and no != "__interrupt__":
                    ao_evento(evento_de_passo(no, atualizacao))
        foto = grafo.get_state(config)
        estado = dict(foto.values)
        interrupcoes = [i for tarefa in foto.tasks for i in tarefa.interrupts]
        if interrupcoes:
            estado["__interrupt__"] = interrupcoes
        return estado

    def enviar(self, agente: str, instrucao: str, tarefa: TarefaA2A, callbacks: Optional[list] = None,
               ao_evento: Optional[Callable] = None) -> RespostaAgente:
        context_id = contexto_a2a(tarefa.demanda_id, agente, tarefa.tentativa)
        inicio = time.perf_counter()
        try:
            estado = self._executar(agente, {"messages": [HumanMessage(content=instrucao)], "tarefa": tarefa.model_dump()},
                                    context_id, callbacks, ao_evento, tarefa)
        except Exception as erro:  # o supervisor decide o que fazer com a falha
            return RespostaAgente(agente=agente, estado="failed", context_id=context_id, erro=f"{type(erro).__name__}: {erro}"[:500],
                                  duracao_s=round(time.perf_counter() - inicio, 2), transporte=self.nome)
        return self._converter(agente, context_id, estado, inicio)

    def retomar(self, agente: str, resposta: Any, context_id: str, task_id: Optional[str] = None, callbacks: Optional[list] = None,
                ao_evento: Optional[Callable] = None) -> RespostaAgente:
        inicio = time.perf_counter()
        estado = self._executar(agente, Command(resume=resposta), context_id, callbacks, ao_evento)
        return self._converter(agente, context_id, estado, inicio)


class TransporteA2A:
    nome = "a2a"

    def __init__(self, base_url: Optional[str] = None, timeout: float = 600, url_coordenadores: Optional[str] = None) -> None:
        self.base_url = (base_url or os.getenv("FABRICA_A2A_URL", "http://127.0.0.1:2024")).rstrip("/")
        # F7.5: os coordenadores rodam num Agent Server próprio (uma run não espera outra do mesmo `langgraph dev`)
        self.url_coordenadores = (url_coordenadores or os.getenv("FABRICA_A2A_URL_COORDENADORES", "http://127.0.0.1:2026")).rstrip("/")
        self.timeout = timeout
        self._ids: dict[str, str] = {}

    def url(self, agente: str) -> str:
        return self.url_coordenadores if agente in COORDENADORES else self.base_url

    def assistant_id(self, agente: str) -> str:
        if agente not in self._ids:
            achados = httpx.post(f"{self.url(agente)}/assistants/search", json={"graph_id": agente, "limit": 5}, timeout=30).raise_for_status().json()
            if not achados:
                raise LookupError(f"Nenhum assistant para o grafo {agente!r} em {self.base_url}")
            self._ids[agente] = achados[0]["assistant_id"]
        return self._ids[agente]

    def cartao(self, agente: str) -> dict:
        return httpx.get(f"{self.url(agente)}/.well-known/agent-card.json", params={"assistant_id": self.assistant_id(agente)}, timeout=30).raise_for_status().json()

    def _enviar_mensagem(self, agente: str, mensagem: dict, ao_evento: Optional[Callable] = None) -> dict:
        url = f"{self.url(agente)}/a2a/{self.assistant_id(agente)}"
        if ao_evento is None:
            corpo = {"jsonrpc": "2.0", "id": uuid.uuid4().hex[:12], "method": "message/send", "params": {"message": mensagem}}
            return httpx.post(url, json=corpo, timeout=self.timeout).raise_for_status().json()
        # message/stream: eventos SSE (task, status-update, artifact-update) remontados numa tarefa final
        corpo = {"jsonrpc": "2.0", "id": uuid.uuid4().hex[:12], "method": "message/stream", "params": {"message": mensagem}}
        tarefa: dict = {"artifacts": [], "status": {}}
        with httpx.stream("POST", url, json=corpo, timeout=self.timeout, headers={"Accept": "text/event-stream"}) as r:
            r.raise_for_status()
            for linha in r.iter_lines():
                if not linha.startswith("data:"):
                    continue
                evento = json.loads(linha[5:].strip())
                if "error" in evento:
                    return evento
                resultado = evento.get("result", {})
                tipo = resultado.get("kind")
                if tipo == "task":
                    tarefa.update({k: v for k, v in resultado.items() if k in ("id", "contextId", "status")})
                    tarefa["artifacts"] += resultado.get("artifacts") or []
                elif tipo == "status-update":
                    tarefa["status"] = resultado.get("status", {})
                    tarefa.setdefault("id", resultado.get("taskId"))
                elif tipo == "artifact-update":
                    tarefa["artifacts"].append(resultado.get("artifact", {}))
                ao_evento({"no": "a2a", "detalhe": f"{tipo}: {(resultado.get('status') or {}).get('state', '')}".rstrip(": ")})
        return {"result": tarefa}

    def _uso(self, context_id: str, agente: str = "") -> dict:
        """Tokens da tarefa, lidos do estado da thread no Agent Server (o contextId do A2A é o thread_id)."""
        try:
            estado = httpx.get(f"{self.url(agente)}/threads/{context_id}/state", timeout=30).raise_for_status().json()
            return (estado.get("values") or {}).get("uso") or {}
        except (httpx.HTTPError, ValueError):
            return {}  # custo desconhecido não impede a entrega do artefato

    def _converter(self, agente: str, context_id: str, resposta: dict, inicio: float) -> RespostaAgente:
        base = {"agente": agente, "context_id": context_id, "duracao_s": round(time.perf_counter() - inicio, 2), "transporte": self.nome}
        if "error" in resposta:
            return RespostaAgente(estado="failed", erro=json.dumps(resposta["error"], ensure_ascii=False)[:500], **base)
        tarefa = resposta.get("result", {})
        estado = tarefa.get("status", {}).get("state")
        partes = [p for a in tarefa.get("artifacts", []) for p in a.get("parts", [])]
        if estado == "input-required":
            valores = [p["data"].get("value") for p in partes if p.get("kind") == "data" and isinstance(p.get("data"), dict) and "value" in p["data"]]
            valor = valores[-1] if valores else {}
            pergunta = valor.get("pergunta") if isinstance(valor, dict) else str(valor)
            return RespostaAgente(estado="input-required", task_id=tarefa.get("id"), pergunta=pergunta,
                                  pedido=valor if isinstance(valor, dict) else None, **base)
        if estado == "completed":
            for parte in reversed(partes):
                if parte.get("kind") == "text":
                    try:
                        artefato = json.loads(parte["text"])
                    except (TypeError, ValueError):
                        continue
                    if isinstance(artefato, dict):
                        uso = self._uso(context_id, agente)
                        return RespostaAgente(estado="completed", task_id=tarefa.get("id"), artefato=artefato, texto=parte["text"][:2000],
                                              tokens=int(uso.get("tokens") or 0), tokens_estimados=bool(uso.get("estimado")), **base)
            return RespostaAgente(estado="failed", task_id=tarefa.get("id"), erro="Tarefa concluída sem artefato JSON.", **base)
        return RespostaAgente(estado="failed", task_id=tarefa.get("id"), erro=f"Estado A2A inesperado: {estado}", **base)

    def enviar(self, agente: str, instrucao: str, tarefa: TarefaA2A, callbacks: Optional[list] = None,
               ao_evento: Optional[Callable] = None) -> RespostaAgente:
        context_id = contexto_a2a(tarefa.demanda_id, agente, tarefa.tentativa)
        mensagem = {"role": "user", "messageId": uuid.uuid4().hex, "contextId": context_id,
                    "parts": [{"kind": "text", "text": instrucao}, {"kind": "data", "data": {"tarefa": tarefa.model_dump()}}]}
        inicio = time.perf_counter()
        try:
            return self._converter(agente, context_id, self._enviar_mensagem(agente, mensagem, ao_evento), inicio)
        except httpx.HTTPError as erro:
            return RespostaAgente(agente=agente, estado="failed", context_id=context_id, erro=f"{type(erro).__name__}: {erro}"[:500], transporte=self.nome)

    def retomar(self, agente: str, resposta: Any, context_id: str, task_id: Optional[str] = None, callbacks: Optional[list] = None,
                ao_evento: Optional[Callable] = None) -> RespostaAgente:
        mensagem = {"role": "user", "messageId": uuid.uuid4().hex, "contextId": context_id, "taskId": task_id,
                    "parts": [{"kind": "data", "data": {"resume": resposta}}]}
        inicio = time.perf_counter()
        return self._converter(agente, context_id, self._enviar_mensagem(agente, mensagem, ao_evento), inicio)


def evento_de_passo(no: str, atualizacao: Any) -> dict:
    """Resumo legível de um passo do especialista, para a interface acompanhar em tempo real."""
    mensagens = (atualizacao or {}).get("messages") or [] if isinstance(atualizacao, dict) else []
    chamadas = [tc["name"] for m in mensagens for tc in (getattr(m, "tool_calls", None) or [])]
    if chamadas:
        return {"no": no, "detalhe": "chamando " + ", ".join(chamadas)}
    nomes = {"receber_tarefa": "tarefa recebida", "entregar": "artefato pronto", "pos_entrega": "conferência final",
             "ferramentas": "ferramentas executadas", "raciocinar": "raciocinando"}
    return {"no": no, "detalhe": nomes.get(no, no)}


def criar_transporte():
    escolhido = os.getenv("FABRICA_TRANSPORTE", "local").strip().lower()
    return TransporteA2A() if escolhido == "a2a" else TransporteLocal()
