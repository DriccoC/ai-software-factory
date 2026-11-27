"""Tech Lead reescrito como `StateGraph` explícito (Bloco 1 do enunciado, fase 1 do plano).

Na etapa 1 o raciocínio ficava escondido no laço do `AgentExecutor` (ou do `create_agent`). Aqui cada
passo é um nó, e as arestas condicionais decidem o próximo:

    START -> aparar_historico -> [primeira_chamada] -> raciocinar --tools_condition--> portao_aprovacao
                                                          ^                                  |
                                                          |------------- ferramentas <-------|
                                                     (tools_condition = "__end__") -> END

- `aparar_historico`: filtering permanente dos passos antigos (ver historico.py).
- `primeira_chamada` (opcional): ordem de chamada fixa para demandas de planejamento. Injeta a primeira
  rodada de ferramentas sem consultar o modelo (padrão "first model" da Aula 2).
- `raciocinar`: o LLM com as ferramentas (trimming e merging só na visão do modelo).
- `tools_condition`: alterna entre raciocínio e ação, no lugar do laço interno do AgentExecutor.
- `portao_aprovacao`: se o modelo pediu uma ferramenta que GRAVA, o grafo pausa com `interrupt()` e
  só continua com `Command(resume=...)`: aprovar, editar ou rejeitar.
- `ferramentas`: `ToolNode` com o catálogo da etapa 1.

Persistência: checkpointer SQLite por `thread_id`. Uma conversa interrompida (processo encerrado,
aprovação pendente) é retomada depois pelo mesmo `thread_id`.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Annotated, Any, Optional, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.types import Command, interrupt
from typing_extensions import NotRequired

from fabrica_agentica.agentes.langgraph_agente import SISTEMA_LANGGRAPH, ferramentas_langgraph
from fabrica_agentica.agentes.tech_lead import historico
from fabrica_agentica.config import DADOS, criar_llm, texto_de

CAMINHO_CHECKPOINTS = DADOS / "checkpoints_tech_lead.db"
ACOES_SENSIVEIS = {"registrar_no_backlog"}
LIMITE_PASSOS = 40


class EstadoTechLead(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    intencao: NotRequired[str]
    entidades: NotRequired[dict]


# ------------------------------------------------------------------------------------- nós
def no_aparar_historico(estado: EstadoTechLead) -> dict:
    remocoes = historico.filtrar_passos_antigos(estado["messages"])
    return {"messages": remocoes} if remocoes else {}


def chamadas_fixas(estado: EstadoTechLead) -> list[dict]:
    """Primeira rodada fixa para planejar uma demanda: capacidade da sprint e normas do manual.

    As duas são sempre necessárias nesse tipo de pedido e os argumentos saem das entidades já
    extraídas, então o modelo não precisa ser consultado para decidi-las."""
    projeto = (estado.get("entidades") or {}).get("projeto")
    pergunta = next((texto_de(m) for m in reversed(estado["messages"]) if isinstance(m, HumanMessage)), "")
    pergunta = pergunta.split("\n\n[Contexto da sessão")[0]
    chamadas = [{"name": "buscar_manual_engenharia", "args": {"consulta_otimizada": pergunta}, "id": f"fixa-{uuid.uuid4().hex[:8]}", "type": "tool_call"}]
    if projeto:
        chamadas.insert(0, {"name": "calcular_capacidade_sprint", "args": {"projeto": projeto}, "id": f"fixa-{uuid.uuid4().hex[:8]}", "type": "tool_call"})
    return chamadas


def no_primeira_chamada(estado: EstadoTechLead) -> dict:
    # id com prefixo "fixa": a contagem de chamadas ao LLM ignora esta mensagem, que não veio do modelo
    return {"messages": [AIMessage(id=f"fixa-{uuid.uuid4().hex[:8]}", content="", tool_calls=chamadas_fixas(estado))]}


def _rota_inicio(primeira_chamada_fixa: bool):
    def rota(estado: EstadoTechLead) -> str:
        if primeira_chamada_fixa and estado.get("intencao") == "planejar_demanda":
            return "primeira_chamada"
        return "raciocinar"

    return rota


def _no_raciocinar(ferramentas: list, sistema: str):
    def raciocinar(estado: EstadoTechLead) -> dict:
        modelo = criar_llm("agente").bind_tools(ferramentas)
        contexto = historico.contexto_para_modelo(estado["messages"])
        resposta = modelo.invoke([SystemMessage(content=sistema), *contexto])
        return {"messages": [resposta]}

    return raciocinar


APROVACOES_EM_TEXTO = {"aprovar", "aprovado", "approve", "sim", "pode registrar", "registrar"}


def decisao_de_registro(decisao) -> dict:
    """Normaliza a resposta da pessoa ao portão de registro.

    Erro achado no tracing da avaliação (F6.8): a resposta podia chegar como texto (a interface trata pausas sem tipo
    como pergunta, e o "cancelar" do double-texting manda "__cancelar__"), e `decisao.get(...)` quebrava com
    AttributeError, derrubando a demanda. Texto que não é uma aprovação explícita vale como rejeição, com o texto
    como motivo: na dúvida, nada é gravado."""
    if isinstance(decisao, dict):
        return (decisao.get("decisions") or [{}])[0] or {}
    texto = str(decisao or "").strip()
    if texto.lower() in APROVACOES_EM_TEXTO:
        return {"type": "approve"}
    motivo = "demanda cancelada" if texto == "__cancelar__" else (texto or "Registro rejeitado pela pessoa revisora.")
    return {"type": "reject", "message": motivo}


def no_portao_aprovacao(estado: EstadoTechLead) -> Command:
    """Pausa antes de qualquer ferramenta que grava. Sem ferramenta sensível, segue direto."""
    ultima: AIMessage = estado["messages"][-1]
    sensiveis = [tc for tc in ultima.tool_calls if tc["name"] in ACOES_SENSIVEIS]
    if not sensiveis:
        return Command(goto="ferramentas")

    decisao = interrupt({
        "tipo": "aprovacao_registro",
        "opcoes": ["approve", "edit", "reject"],
        "action_requests": [
            {"name": tc["name"], "args": tc["args"], "description": "Grava no backlog e abre issues: exige aprovação humana."}
            for tc in sensiveis
        ],
        "review_configs": [{"action_name": tc["name"], "allowed_decisions": ["approve", "edit", "reject"]} for tc in sensiveis],
    })
    escolha = decisao_de_registro(decisao)
    tipo = escolha.get("type")

    if tipo == "approve":
        return Command(goto="ferramentas")
    if tipo == "edit":
        editada = escolha.get("edited_action", {})
        chamadas = [
            {**tc, "args": editada.get("args", tc["args"])} if tc["name"] == editada.get("name", tc["name"]) and tc in sensiveis else tc
            for tc in ultima.tool_calls
        ]
        return Command(goto="ferramentas", update={"messages": [AIMessage(id=ultima.id, content=ultima.content, tool_calls=chamadas)]})

    motivo = escolha.get("message") or "Registro rejeitado pela pessoa revisora."
    recusas = [
        ToolMessage(tool_call_id=tc["id"], name=tc["name"], content=json.dumps({"status": "rejeitado", "motivo": motivo}, ensure_ascii=False))
        for tc in ultima.tool_calls
    ]
    return Command(goto="raciocinar", update={"messages": recusas})


# ------------------------------------------------------------------------------------- grafo
def construir_grafo(
    ferramentas: Optional[list] = None,
    sistema: str = SISTEMA_LANGGRAPH,
    com_aprovacao: bool = True,
    primeira_chamada_fixa: bool = False,
) -> StateGraph:
    """Monta o grafo (sem compilar). `com_aprovacao=False` serve aos sub-agentes que só leem."""
    ferramentas = ferramentas if ferramentas is not None else ferramentas_langgraph()
    if not com_aprovacao:
        ferramentas = [f for f in ferramentas if f.name not in ACOES_SENSIVEIS]

    g = StateGraph(EstadoTechLead)
    g.add_node("aparar_historico", no_aparar_historico)
    g.add_node("primeira_chamada", no_primeira_chamada)
    g.add_node("raciocinar", _no_raciocinar(ferramentas, sistema))
    g.add_node("ferramentas", ToolNode(ferramentas))

    g.add_edge(START, "aparar_historico")
    g.add_conditional_edges("aparar_historico", _rota_inicio(primeira_chamada_fixa), ["primeira_chamada", "raciocinar"])
    if com_aprovacao:
        g.add_node("portao_aprovacao", no_portao_aprovacao, destinations=("ferramentas", "raciocinar"))
        g.add_conditional_edges("raciocinar", tools_condition, {"tools": "portao_aprovacao", END: END})
        g.add_edge("primeira_chamada", "portao_aprovacao")
    else:
        g.add_conditional_edges("raciocinar", tools_condition, {"tools": "ferramentas", END: END})
        g.add_edge("primeira_chamada", "ferramentas")
    g.add_edge("ferramentas", "raciocinar")
    return g


def abrir_checkpointer(caminho: Optional[Path] = None) -> SqliteSaver:
    return SqliteSaver(sqlite3.connect(caminho or CAMINHO_CHECKPOINTS, check_same_thread=False))


class TechLeadGrafo:
    """Mesma interface do AgenteLangGraph da etapa 1 (`invocar` e `decidir`), agora com o grafo explícito."""

    def __init__(self, checkpointer: Any = None, primeira_chamada_fixa: bool = False) -> None:
        self.checkpointer = checkpointer or abrir_checkpointer()
        self.grafo = construir_grafo(primeira_chamada_fixa=primeira_chamada_fixa).compile(checkpointer=self.checkpointer)

    @staticmethod
    def _config(thread_id: str, callbacks: list | None = None) -> dict:
        return {"configurable": {"thread_id": thread_id}, "callbacks": callbacks or [], "recursion_limit": LIMITE_PASSOS}

    def mensagens(self, thread_id: str) -> list[AnyMessage]:
        return self.grafo.get_state(self._config(thread_id)).values.get("messages", [])

    @staticmethod
    def _resultado(estado: dict, ids_anteriores: set[str], inicio: float) -> dict:
        novas = [m for m in estado["messages"] if m.id not in ids_anteriores]
        passos, chamadas = [], {}
        for m in novas:
            if isinstance(m, AIMessage):
                for tc in m.tool_calls or []:
                    chamadas[tc["id"]] = tc
            elif isinstance(m, ToolMessage):
                tc = chamadas.get(m.tool_call_id, {})
                passos.append({"ferramenta": m.name or tc.get("name"), "argumentos": tc.get("args", {}), "observacao": texto_de(m) or str(m.content)})
        interrupcao = estado.get("__interrupt__")
        pendente = None
        if interrupcao:
            pendente = {"tipo": "langgraph_hitl", "requisicao": json.loads(json.dumps(interrupcao[0].value, default=str))}
        ultima = estado["messages"][-1] if estado["messages"] else None
        resposta = texto_de(ultima) if isinstance(ultima, AIMessage) and not ultima.tool_calls and not pendente else ""
        chamadas_llm = sum(1 for m in novas if isinstance(m, AIMessage) and not str(m.id or "").startswith("fixa"))
        return {"resposta": resposta, "passos": passos, "pendente": pendente, "duracao_s": round(time.perf_counter() - inicio, 2),
                "mensagens_novas": novas, "chamadas_llm": chamadas_llm}

    def invocar(self, mensagem: str, thread_id: str, callbacks: list | None = None,
                intencao: Optional[str] = None, entidades: Optional[dict] = None) -> dict:
        inicio = time.perf_counter()
        config = self._config(thread_id, callbacks)
        anteriores = {m.id for m in self.mensagens(thread_id)}
        entrada: dict = {"messages": [HumanMessage(content=mensagem)]}
        if intencao:
            entrada["intencao"] = intencao
        if entidades is not None:
            entrada["entidades"] = entidades
        estado = self.grafo.invoke(entrada, config=config, version="v1")
        return self._resultado(estado, anteriores, inicio)

    def decidir(self, thread_id: str, aprovar: bool, motivo: str = "", callbacks: list | None = None,
                argumentos_editados: Optional[dict] = None) -> dict:
        """Retoma o grafo pausado no portão de aprovação: aprova, edita ou rejeita."""
        inicio = time.perf_counter()
        config = self._config(thread_id, callbacks)
        anteriores = {m.id for m in self.mensagens(thread_id)}
        if argumentos_editados is not None:
            decisao = {"type": "edit", "edited_action": {"name": "registrar_no_backlog", "args": argumentos_editados}}
        elif aprovar:
            decisao = {"type": "approve"}
        else:
            decisao = {"type": "reject", "message": motivo or "Registro rejeitado pela pessoa revisora."}
        estado = self.grafo.invoke(Command(resume={"decisions": [decisao]}), config=config, version="v1")
        return self._resultado(estado, anteriores, inicio)
