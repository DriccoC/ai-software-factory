"""Arquitetura alternativa ao ReAct: Plan-and-Execute (Bloco 1 do enunciado, Aula 2 §5).

    START -> planejar -> executar_passo -> replanejar --concluído--> END
                              ^                |
                              |-- passos restantes

- `planejar`: o modelo escreve um plano explícito (1 a 5 passos) ANTES de agir.
- `executar_passo`: um executor ReAct (o mesmo grafo do Tech Lead, sem a ferramenta que grava) cumpre
  só o primeiro passo pendente.
- `replanejar`: com os resultados até aqui, o modelo decide se já pode responder ou ajusta os passos.

A comparação com o ReAct (corretude, latência, chamadas ao modelo e às ferramentas) está em
scripts/comparar_raciocinio.py.
"""

from __future__ import annotations

import json
import operator
import time
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.tech_lead.grafo import construir_grafo
from fabrica_agentica.config import criar_llm, texto_de
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas.catalogo import FERRAMENTAS

LIMITE_PASSOS = 6


class PlanoExecucao(BaseModel):
    objetivo: str = Field(description="O que a resposta final precisa entregar ao usuário")
    passos: list[str] = Field(description="1 a 5 passos curtos, em ordem, cada um executável com as ferramentas disponíveis")


class Replanejamento(BaseModel):
    concluido: bool = Field(description="true se os resultados já bastam para responder ao usuário")
    resposta_final: str = Field(default="", description="A resposta ao usuário, se concluido=true (conclusão primeiro, depois fundamentos com fonte)")
    passos_restantes: list[str] = Field(default_factory=list, description="Os passos que ainda faltam, se concluido=false")


class EstadoPlanExecute(TypedDict, total=False):
    pergunta: str
    objetivo: str
    plano: list[str]
    executados: Annotated[list[dict], operator.add]
    resposta: str
    chamadas_llm: Annotated[int, operator.add]


def _catalogo() -> str:
    return "\n".join(f"- {f.name}: {f.description.splitlines()[0][:140]}" for f in FERRAMENTAS if f.name != "propor_registro_backlog")


def _resultados(executados: list[dict]) -> str:
    if not executados:
        return "(nenhum passo executado ainda)"
    return "\n".join(f"{i}. {e['passo']}\n   RESULTADO: {e['resultado'][:1500]}" for i, e in enumerate(executados, 1))


def no_planejar(estado: EstadoPlanExecute) -> dict:
    plano: PlanoExecucao = criar_llm("agente").with_structured_output(PlanoExecucao, method="json_schema").invoke(
        "Você é o Tech Lead Agêntico. Antes de agir, escreva um plano explícito para atender à demanda, com 1 a 5 "
        "passos executáveis com as ferramentas abaixo. Não execute nada agora. Português do Brasil.\n\n"
        f"FERRAMENTAS:\n{_catalogo()}\n\nDEMANDA: {estado['pergunta']}\n\n"
    )
    return {"objetivo": plano.objetivo, "plano": plano.passos[:5] or [estado["pergunta"]], "chamadas_llm": 1}


def _executor():
    return construir_grafo(com_aprovacao=False).compile()


def no_executar_passo(estado: EstadoPlanExecute) -> dict:
    passo, *restantes = estado["plano"]
    instrucao = (
        f"DEMANDA: {estado['pergunta']}\n\nPASSO A EXECUTAR AGORA: {passo}\n\n"
        f"RESULTADOS DOS PASSOS ANTERIORES:\n{_resultados(estado.get('executados', []))}\n\n"
        "Execute somente este passo com as ferramentas e devolva o resultado objetivo do passo."
    )
    final = _executor().invoke({"messages": [HumanMessage(content=instrucao)]}, config={"recursion_limit": 20})
    msgs = final["messages"]
    chamadas = {tc["id"]: tc for m in msgs if isinstance(m, AIMessage) for tc in (m.tool_calls or [])}
    ferramentas = [
        {"ferramenta": m.name, "argumentos": chamadas.get(m.tool_call_id, {}).get("args", {}), "observacao": texto_de(m) or str(m.content)}
        for m in msgs if isinstance(m, ToolMessage)
    ]
    llm = sum(1 for m in msgs if isinstance(m, AIMessage))
    return {"plano": restantes, "executados": [{"passo": passo, "resultado": texto_de(msgs[-1]), "ferramentas": ferramentas}], "chamadas_llm": llm}


def no_replanejar(estado: EstadoPlanExecute) -> dict:
    forcar = len(estado.get("executados", [])) >= LIMITE_PASSOS or not estado.get("plano")
    decisao: Replanejamento = criar_llm("agente").with_structured_output(Replanejamento, method="json_schema").invoke(
        "Você é o Tech Lead Agêntico executando um plano. Com os resultados abaixo, decida se já dá para responder ao "
        "usuário. Se der, escreva a resposta final (conclusão primeiro, depois fundamentos com a fonte entre "
        "parênteses, sem inventar números). Se não, liste só os passos que ainda faltam. "
        + ("Os passos acabaram: conclua agora com o que há. " if forcar else "")
        + "Português do Brasil.\n\n"
        f"DEMANDA: {estado['pergunta']}\n\nOBJETIVO: {estado.get('objetivo', '')}\n\n"
        f"PASSOS RESTANTES DO PLANO: {json.dumps(estado.get('plano', []), ensure_ascii=False)}\n\n"
        f"RESULTADO DO ÚLTIMO PASSO: {(estado.get('executados') or [{}])[-1].get('resultado', '')[:3000]}\n\n"
        f"TODOS OS RESULTADOS:\n{_resultados(estado.get('executados', []))}"
    )
    if decisao.concluido or forcar:
        return {"resposta": decisao.resposta_final or (estado.get("executados") or [{}])[-1].get("resultado", ""), "plano": [], "chamadas_llm": 1}
    return {"plano": decisao.passos_restantes[:5], "chamadas_llm": 1}


def _rota_apos_replanejar(estado: EstadoPlanExecute) -> str:
    return END if estado.get("resposta") else "executar_passo"


def construir_plan_execute() -> StateGraph:
    g = StateGraph(EstadoPlanExecute)
    g.add_node("planejar", no_planejar)
    g.add_node("executar_passo", no_executar_passo)
    g.add_node("replanejar", no_replanejar)
    g.add_edge(START, "planejar")
    g.add_edge("planejar", "executar_passo")
    g.add_edge("executar_passo", "replanejar")
    g.add_conditional_edges("replanejar", _rota_apos_replanejar, ["executar_passo", END])
    return g


def responder(pergunta: str, callbacks: list | None = None) -> dict:
    """Roda o Plan-and-Execute e devolve resposta, passos de ferramenta, plano e métricas."""
    inicio = time.perf_counter()
    grafo = construir_plan_execute().compile()
    final = grafo.invoke({"pergunta": pergunta, "executados": [], "chamadas_llm": 0}, config={"callbacks": callbacks or [], "recursion_limit": 40})
    passos = [f for e in final.get("executados", []) for f in e["ferramentas"]]
    return {
        "resposta": final.get("resposta", ""),
        "passos": passos,
        "plano_executado": [e["passo"] for e in final.get("executados", [])],
        "chamadas_llm": final.get("chamadas_llm", 0),
        "duracao_s": round(time.perf_counter() - inicio, 2),
    }


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("PlanoExecucao")
def _plano_demo(texto: str) -> dict:
    pergunta = roteiro.ultimo_texto_usuario(texto)
    return {"objetivo": f"Responder: {pergunta}", "passos": [pergunta]}


@roteiro.registrar_estruturador("Replanejamento")
def _replanejamento_demo(texto: str) -> dict:
    ultimo = texto.split("RESULTADO DO ÚLTIMO PASSO:", 1)[-1].split("\n\nTODOS OS RESULTADOS:", 1)[0].strip()
    return {"concluido": True, "resposta_final": ultimo, "passos_restantes": []}
