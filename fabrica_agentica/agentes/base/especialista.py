"""Grafo genérico de um especialista autônomo da fábrica.

    START -> receber_tarefa -> [nós de preparo] -> raciocinar --tools_condition--> ferramentas -> raciocinar
                                                        +-- (rodada repetida) --> avisar_repeticao -> raciocinar
                                                        +-- (fim do raciocínio ou limite de rodadas) --> entregar -> [pós-entrega] -> END

- `receber_tarefa`: transforma a DataPart `tarefa` numa mensagem para o modelo.
- nós de preparo (opcionais): ex. pedir um dado que falta com interrupt() (vira "input-required" no A2A)
  ou preparar o workspace do Gerador.
- `raciocinar` + `ferramentas`: o ciclo ReAct do próprio especialista, com as ferramentas dele.
- `avisar_repeticao`: a rodada que só repete as chamadas da rodada anterior, com os mesmos argumentos, não é executada.
  O modelo recebe o aviso de que o resultado não muda; se insistir, a tarefa vai para a entrega (F7.6).
- `entregar`: saída estruturada (Pydantic) no esquema do agente. O JSON vai no texto da última
  AIMessage (o artefato A2A) e na chave `resultado`.

Cada especialista tem prompt, ferramentas, modelo e memória (thread) próprios: o supervisor só conhece
o Agent Card e o contrato (agentes/base/contrato.py).
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Callable, Optional, Sequence

from langchain_core.callbacks import get_usage_metadata_callback
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel

from fabrica_agentica.agentes.base.cartao import CartaoAgente
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.tech_lead import historico
from fabrica_agentica.config import criar_llm
from fabrica_agentica.grafo.guardrails import conferir_ferramentas
from fabrica_agentica.memoria import store

log = logging.getLogger(__name__)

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


AVISO_REPETICAO = (
    "CHAMADA REPETIDA, NÃO EXECUTADA: {nome} com os mesmos argumentos acabou de ser executada e o resultado não muda. "
    "Use o resultado anterior. Se já tem o que precisa, termine o raciocínio para entregar o artefato."
)


def _rodadas_de_ferramentas(mensagens: Sequence) -> list[AIMessage]:
    inicio = max((i for i, m in enumerate(mensagens) if isinstance(m, HumanMessage)), default=0)
    return [m for m in mensagens[inicio:] if isinstance(m, AIMessage) and m.tool_calls]


def _assinatura(chamada: dict) -> str:
    return chamada["name"] + json.dumps(chamada.get("args") or {}, sort_keys=True, ensure_ascii=False, default=str)


def so_repete_a_rodada_anterior(mensagens: Sequence) -> bool:
    """A última rodada de ferramentas só repete chamadas da rodada anterior, com os mesmos argumentos.

    Achado da F7.6: na célula de qualidade em LangGraph, o QA (Qwen 2.5 14B) executou a mesma suíte de testes 18 vezes
    seguidas, sempre com o mesmo resultado, até o watchdog e o limite de rodadas o pararem. O CrewAI traz essa proteção
    pronta (`_check_tool_repeated_usage`). Só conta a repetição **consecutiva**: o ciclo escrever teste → executar →
    escrever → executar continua permitido, porque entre duas execuções iguais houve uma escrita."""
    rodadas = _rodadas_de_ferramentas(mensagens)
    if len(rodadas) < 2:
        return False
    anteriores = {_assinatura(c) for c in rodadas[-2].tool_calls}
    return all(_assinatura(c) in anteriores for c in rodadas[-1].tool_calls)


def _ja_avisado(mensagens: Sequence) -> bool:
    """A rodada anterior já foi uma repetição avisada (o modelo insistiu)."""
    rodadas = _rodadas_de_ferramentas(mensagens)
    if len(rodadas) < 2:
        return False
    ids = {c["id"] for c in rodadas[-2].tool_calls}
    return any(isinstance(m, ToolMessage) and m.tool_call_id in ids and str(m.content).startswith("CHAMADA REPETIDA") for m in mensagens)


def _caracteres(mensagens: Sequence) -> int:
    return sum(len(str(m.content)) + len(json.dumps(getattr(m, "tool_calls", None) or [], default=str)) for m in mensagens)


def uso_da_tarefa(mensagens: Sequence, sistema: str) -> dict:
    """Tokens das chamadas ao modelo desde a última tarefa: usage_metadata quando o provedor informa, senão estimativa
    (contexto de entrada + saída, em caracteres/4)."""
    inicio = max((i for i, m in enumerate(mensagens) if isinstance(m, HumanMessage)), default=0)
    tokens, estimado = 0, False
    for i in range(inicio, len(mensagens)):
        m = mensagens[i]
        if not isinstance(m, AIMessage):
            continue
        uso = getattr(m, "usage_metadata", None)
        if uso and uso.get("total_tokens"):
            tokens += int(uso["total_tokens"])
        else:
            estimado = True
            tokens += (len(sistema) + _caracteres(mensagens[: i + 1])) // 4
    return {"tokens": tokens, "estimado": estimado}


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
    memoria: Sequence[tuple[str, tuple[str, ...]]] = (),
) -> StateGraph:
    """`memoria`: namespaces compartilhados do Store que o agente lê, como (título, namespace). A memória privada
    (`("agentes", nome)`) é sempre lida e escrita. A leitura filtra pelo projeto da tarefa."""
    conferir_ferramentas(cartao.nome, ferramentas)  # guardrail: lista de permissão do agente

    def receber_tarefa(estado: EstadoEspecialista) -> dict:
        atualizacao = _no_receber_tarefa(estado)
        projeto = store.projeto_da_tarefa(estado.get("tarefa"))
        if not atualizacao or not projeto:
            return atualizacao
        try:
            blocos = {titulo: store.recordar(ns, projeto) for titulo, ns in memoria}
            blocos["SUAS ENTREGAS ANTERIORES NESTE PROJETO (memória privada)"] = store.recordar(store.ns_privado(cartao.nome), projeto)
            texto = store.texto_de_memoria(blocos)
        except Exception as erro:  # memória é contexto: se o store falhar, o agente trabalha sem ela
            log.warning("memória de longo prazo indisponível para %s: %s", cartao.nome, erro)
            texto = None
        if texto:  # antes da tarefa: a tarefa continua sendo a última mensagem humana
            memoria_msg = HumanMessage(content=texto, id=f"memoria-{uuid.uuid5(uuid.NAMESPACE_OID, texto)}")
            atualizacao = {**atualizacao, "messages": [memoria_msg, *atualizacao["messages"]]}
        return atualizacao

    def guardar_na_memoria_privada(estado: EstadoEspecialista, dados: dict) -> None:
        tarefa = estado.get("tarefa") or {}
        projeto = store.projeto_da_tarefa(tarefa)
        if not projeto or not tarefa.get("demanda_id"):
            return
        try:
            store.lembrar(store.ns_privado(cartao.nome), {"projeto": projeto, "demanda_id": tarefa["demanda_id"], "skill": tarefa.get("skill"),
                                                         "resumo": json.dumps(dados, ensure_ascii=False, default=str)[:1500]},
                          chave=f"{tarefa['demanda_id']}:{tarefa.get('skill')}")
        except Exception as erro:
            log.warning("não gravou a memória privada de %s: %s", cartao.nome, erro)

    def _llm(estado: EstadoEspecialista):
        return criar_llm(cartao.papel_modelo, contingencia=bool((estado.get("tarefa") or {}).get("contingencia")))

    def raciocinar(estado: EstadoEspecialista) -> dict:
        modelo = _llm(estado).bind_tools(ferramentas)
        resposta = modelo.invoke([SystemMessage(content=sistema), *historico.contexto_para_modelo(estado["messages"])])
        return {"messages": [resposta]}

    def rota_apos_raciocinar(estado: EstadoEspecialista) -> str:
        limite = int((estado.get("tarefa") or {}).get("limite_iteracoes", 12))
        if _rodadas_desde_a_tarefa(estado["messages"]) > limite:
            return "entregar"  # guardrail: limite de rodadas de ferramentas por tarefa
        if tools_condition(estado) != "tools":
            return "entregar"
        if so_repete_a_rodada_anterior(estado["messages"]):  # guardrail: chamada repetida (F7.6)
            return "entregar" if _ja_avisado(estado["messages"]) else "avisar_repeticao"
        return "ferramentas"

    def avisar_repeticao(estado: EstadoEspecialista) -> dict:
        chamadas = estado["messages"][-1].tool_calls
        log.info("%s repetiu %s; a rodada não foi executada", cartao.nome, [c["name"] for c in chamadas])
        return {"messages": [ToolMessage(content=AVISO_REPETICAO.format(nome=c["name"]), tool_call_id=c["id"], name=c["name"]) for c in chamadas]}

    def entregar(estado: EstadoEspecialista) -> dict:
        estruturador = _llm(estado).with_structured_output(esquema_saida, method="json_schema")
        contexto = [SystemMessage(content=sistema), *_contexto_seguro(estado["messages"]), HumanMessage(content=INSTRUCAO_ENTREGA)]
        with get_usage_metadata_callback() as medidor:
            artefato = estruturador.invoke(contexto)
        dados = artefato.model_dump(mode="json") if isinstance(artefato, BaseModel) else dict(artefato)
        guardar_na_memoria_privada(estado, dados)
        uso = uso_da_tarefa(estado["messages"], sistema)
        tokens_entrega = sum(int(u.get("total_tokens") or 0) for u in medidor.usage_metadata.values())
        if not tokens_entrega:
            uso["estimado"] = True
            tokens_entrega = (_caracteres(contexto) + len(json.dumps(dados, default=str))) // 4
        uso["tokens"] += tokens_entrega
        return {"resultado": dados, "uso": uso, "messages": [AIMessage(content=json.dumps(dados, ensure_ascii=False))]}

    g = StateGraph(EstadoEspecialista)
    g.add_node("receber_tarefa", receber_tarefa)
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
        g.add_node("avisar_repeticao", avisar_repeticao)
        g.add_edge(anterior, "raciocinar")
        g.add_conditional_edges("raciocinar", rota_apos_raciocinar, ["ferramentas", "avisar_repeticao", "entregar"])
        g.add_edge("ferramentas", "raciocinar")
        g.add_edge("avisar_repeticao", "raciocinar")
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
