"""Coordenador de célula da versão hierárquica (F7.5): um líder que supervisiona a própria subárvore.

O Tech Lead da versão 2 não fala com os especialistas de planejamento e de engenharia: chama o líder da célula por
um AgentTool, e o líder coordena os membros, também por AgentTool. O padrão é a Árvore de Supervisão do cap. 5: cada
supervisor cuida do ciclo de vida dos filhos, e a falha de um filho é tratada na célula antes de subir.

    START -> receber_tarefa -> controlador --(fonte elegível)--> delegar_<membro> --> controlador ...
                                   |                                  |
                                   |                                  +--input-required--> perguntar --> controlador
                                   |                                  +--falha--> entregar (com o que ficou pronto)
                                   +--qualidade--> despachar_qualidade (Send) --> delegar_<revisor|qa|seguranca> --> consenso --> controlador
                                   +--escalar--> escalar (interrupt) --> controlador | entregar
                                   +--concluir--> entregar -> END

- **Sub-quadro:** o líder monta um QuadroFabrica só com as seções que recebeu (`tarefa.entradas`) e deixa os membros
  escreverem nas próprias seções, com a mesma conferência de permissão do quadro do Tech Lead.
- **Controlador:** o mesmo controlador do Blackboard da F7.2, com as fontes da célula.
- **Perguntas e escalonamentos:** o pedido de um membro (input-required) vira um interrupt do líder, então o líder também
  fica input-required para quem o chamou. O Tech Lead repassa o pedido à pessoa e retoma o líder com a resposta. O
  líder, então, retoma o membro.
- **Resultado:** o líder não grava no quadro do Tech Lead. Ele devolve as `escritas` que os membros fizeram nesta
  chamada, e o quadro do Tech Lead confere a permissão de cada uma, de modo que a autoria de cada seção continua sendo
  do especialista. Devolve também os custos de cada membro, a trajetória da célula e, se um membro falhou mesmo com o
  watchdog, a `falha` junto com tudo o que já ficou pronto. Uma nova rodada recebe essas seções e continua de onde
  parou.
"""

from __future__ import annotations

import json
import operator
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, Optional, TypedDict

from langchain_core.messages import AIMessage, AnyMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, Send, interrupt
from typing_extensions import NotRequired

from fabrica_agentica.agentes.base.agent_tool import AgentTool
from fabrica_agentica.agentes.base.cartao import CartaoAgente
from fabrica_agentica.agentes.base.contrato import RespostaAgente
from fabrica_agentica.grafo.controle import FonteConhecimento, selecionar
from fabrica_agentica.grafo.estado import (NOVO_QUADRO, PERMISSOES, SECOES_ACUMULATIVAS, QuadroFabrica, escrever_no_quadro, escrita,
                                           fatia_para, ler_quadro)


class EstadoCoordenador(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    tarefa: NotRequired[dict]
    resultado: NotRequired[dict]
    uso: NotRequired[dict]
    quadro: NotRequired[Annotated[dict, escrever_no_quadro]]
    escritas: NotRequired[Annotated[list[dict], operator.add]]  # o que os membros produziram nesta chamada
    trajetoria: NotRequired[Annotated[list[dict], operator.add]]
    pendente: NotRequired[Optional[dict]]
    falha: NotRequired[Optional[dict]]
    revisoes: NotRequired[Annotated[list[dict], operator.add]]
    escalonamentos: NotRequired[Annotated[list[dict], operator.add]]
    limite_iteracoes: NotRequired[int]
    encerrada: NotRequired[bool]
    paralelo: NotRequired[bool]  # só na carga do Send


@dataclass
class Celula:
    cartao: CartaoAgente
    membros: list[str]
    fontes: list[FonteConhecimento]
    gatilho: Callable[[str, dict], bool]
    situacao: Callable[[EstadoCoordenador], dict]
    skill_de: Callable[[str, dict], str]
    instrucao_de: Callable[[str, EstadoCoordenador, dict], str] = lambda membro, estado, s: ""
    paralelos: dict[str, str] = field(default_factory=dict)  # fonte "qualidade": membro -> skill, em paralelo
    consenso: Optional[Callable[[EstadoCoordenador], Command]] = None
    escalar: Optional[Callable[[dict], bool]] = None  # quando a decisão sobe para quem chamou a célula


def dono_da_secao(secao: str) -> str:
    donos = sorted(d for d in PERMISSOES.get(secao, set()) if d != "*")
    return donos[0] if donos else "tech_lead"


def quadro_inicial(entradas: dict) -> list:
    """As seções recebidas, reescritas no sub-quadro com o autor de origem (o dono da seção)."""
    escritas: list = [NOVO_QUADRO]
    for secao, valor in (entradas or {}).items():
        if secao == "pareceres" and isinstance(valor, dict):
            escritas += [escrita(agente, f"pareceres.{agente}", parecer) for agente, parecer in valor.items()]
        elif secao in SECOES_ACUMULATIVAS and isinstance(valor, list):
            escritas += [escrita("*" if "*" in PERMISSOES[secao] else dono_da_secao(secao), secao, item) for item in valor]
        elif secao in QuadroFabrica.model_fields and secao != "historico" and valor not in (None, {}, []):
            escritas.append(escrita(dono_da_secao(secao), secao, valor))
    return escritas


def custo_do_membro(resposta: RespostaAgente) -> dict:
    return escrita(resposta.agente, "custos", {"agente": resposta.agente, "duracao_s": resposta.duracao_s, "transporte": resposta.transporte,
                                              "estado": resposta.estado, "tokens": resposta.tokens, "tokens_estimados": resposta.tokens_estimados,
                                              "tentativas": len(resposta.tentativas) or 1,
                                              **({"watchdog": resposta.tentativas} if len(resposta.tentativas) > 1 or resposta.estado == "failed" else {}),
                                              **({"erro": (resposta.erro or "")[:500]} if resposta.estado == "failed" else {})})


def construir_coordenador(celula: Celula, transporte: Any = None) -> StateGraph:
    cache: dict[str, Any] = {"t": transporte}

    def obter_transporte():
        if not cache.get("pronto"):
            from fabrica_agentica.a2a.transporte import criar_transporte
            from fabrica_agentica.a2a.watchdog import Watchdog

            base = cache["t"] if cache["t"] is not None else criar_transporte()
            cache["t"] = base if isinstance(base, Watchdog) else Watchdog(base)  # F7.3 também dentro da célula
            cache["pronto"] = True
        return cache["t"]

    def ferramenta(membro: str) -> AgentTool:
        from fabrica_agentica.a2a.transporte import modulo_do_agente

        return AgentTool(modulo_do_agente(membro).CARTAO, obter_transporte)

    def receber_tarefa(estado: EstadoCoordenador) -> dict:
        tarefa = estado.get("tarefa") or {}
        entradas = dict(tarefa.get("entradas") or {})
        limite = entradas.pop("limite_iteracoes", None)
        return {"quadro": quadro_inicial(entradas), **({"limite_iteracoes": int(limite)} if limite else {})}

    def controlador(estado: EstadoCoordenador) -> Command:
        if estado.get("falha") or estado.get("encerrada"):
            return Command(goto="entregar")
        s = celula.situacao(estado)
        if celula.escalar and celula.escalar(s):
            return Command(goto="escalar")
        selecao = selecionar(celula.fontes, celula.gatilho, s)
        if selecao.escolhido == "concluir":
            return Command(goto="entregar", update={"trajetoria": [{"decisao": "concluir", **selecao.registro()}]})
        skill = "+".join(celula.paralelos.values()) if selecao.escolhido == "qualidade" else celula.skill_de(selecao.escolhido, s)
        passo = {"agente": selecao.escolhido, "decisao": selecao.escolhido, "skill": skill, "iteracao": s.get("iteracao"), **selecao.registro()}
        destino = "despachar_qualidade" if selecao.escolhido == "qualidade" else f"delegar_{selecao.escolhido}"
        return Command(goto=destino, update={"trajetoria": [passo]})

    def aplicar(resposta: RespostaAgente, paralelo: bool = False) -> Command:
        custo = custo_do_membro(resposta)
        secao = ferramenta(resposta.agente).cartao.secao_quadro
        secao = f"pareceres.{resposta.agente}" if secao == "pareceres" else secao
        if resposta.estado == "completed":
            nova = escrita(resposta.agente, secao, resposta.artefato)
            atualizacao: dict = {"quadro": [nova, custo], "escritas": [nova, custo]}
            if not paralelo:
                atualizacao["pendente"] = None
            return Command(goto="consenso" if paralelo else "controlador", update=atualizacao)
        if paralelo:  # ramo do fan-out: sem parecer, o consenso decide "indeciso"
            return Command(goto="consenso", update={"quadro": [custo], "escritas": [custo]})
        if resposta.estado == "input-required":
            pendente = {"agente": resposta.agente, "pergunta": resposta.pergunta, "pedido": resposta.pedido,
                        "context_id": resposta.context_id, "task_id": resposta.task_id}
            return Command(goto="perguntar", update={"pendente": pendente, "quadro": [custo], "escritas": [custo]})
        falha = {"agente": resposta.agente, "erro": (resposta.erro or "")[:500], "tentativas": resposta.tentativas}
        return Command(goto="entregar", update={"falha": falha, "pendente": None, "quadro": [custo], "escritas": [custo]})

    def no_delegar(membro: str):
        def delegar(estado: EstadoCoordenador) -> Command:
            paralelo = bool(estado.get("paralelo"))
            s = celula.situacao(estado)
            skill = celula.paralelos[membro] if paralelo else celula.skill_de(membro, s)
            quadro = ler_quadro(estado.get("quadro"))
            entradas = fatia_para(quadro, membro)
            if "iteracao" in s:
                entradas["iteracao"] = s["iteracao"]
            instrucao = f"Skill {skill}. Demanda: {(quadro.demanda or {}).get('texto', '')}"
            extra = celula.instrucao_de(membro, estado, s)
            if extra:
                instrucao += "\n\n" + extra
            tarefa = estado.get("tarefa") or {}
            resposta = ferramenta(membro).chamar(tarefa.get("demanda_id", "?"), skill, instrucao, entradas, tentativa=int(tarefa.get("tentativa") or 1))
            return aplicar(resposta, paralelo=paralelo)

        return delegar

    def despachar_qualidade(estado: EstadoCoordenador) -> Command:
        carga = {**estado, "paralelo": True}
        return Command(goto=[Send(f"delegar_{membro}", carga) for membro in celula.paralelos])

    def perguntar(estado: EstadoCoordenador) -> Command:
        pendente = estado["pendente"]
        pedido = pendente.get("pedido") or {"tipo": "pergunta_de_especialista", "agente": pendente["agente"], "pergunta": pendente["pergunta"]}
        resposta = interrupt({**pedido, "celula": celula.cartao.nome})
        if str(resposta).strip().lower() in ("__cancelar__", "cancelar"):
            return Command(goto="entregar", update={"pendente": None, "encerrada": True})
        retomada = ferramenta(pendente["agente"]).retomar(resposta, context_id=pendente["context_id"], task_id=pendente.get("task_id"))
        return aplicar(retomada)

    def escalar(estado: EstadoCoordenador) -> Command:
        s = celula.situacao(estado)
        q = ler_quadro(estado.get("quadro"))
        consenso = q.consenso or {}
        revisor = q.pareceres.get("revisor") or {}
        bloqueantes = consenso.get("portoes_objetivos", []) + [f"{a.get('arquivo')}: {a.get('descricao')}" for a in revisor.get("achados") or []
                                                               if a.get("severidade") == "bloqueante"]
        motivo = f"Consenso '{consenso.get('decisao')}' na iteração {s.get('iteracao')} (placar {consenso.get('placar')}): {consenso.get('motivo')}"
        resposta = interrupt({"tipo": "escalonamento", "agente": "qualidade", "celula": celula.cartao.nome, "motivo": motivo,
                              "votos": consenso.get("votos"), "bloqueantes": bloqueantes[:10], "opcoes": ["aceitar", "mais_uma_iteracao", "encerrar"]})
        escolha = (resposta.get("escolha") if isinstance(resposta, dict) else str(resposta)).strip().lower()
        escolha = escolha if escolha in ("aceitar", "mais_uma_iteracao", "encerrar") else "encerrar"
        registro = {"escolha": escolha, "iteracao": s.get("iteracao"), "bloqueantes": len(bloqueantes), "celula": celula.cartao.nome}
        if escolha == "mais_uma_iteracao":
            atualizacao: dict = {"escalonamentos": [registro], "limite_iteracoes": (s.get("iteracao") or 0) + 1}
            if consenso.get("decisao") == "indeciso":  # sem crítica objetiva: a rodada extra é uma nova avaliação
                nova = escrita(celula.cartao.nome, "consenso", {**consenso, "decisao": "ajustar", "motivo": "nova rodada pedida pela pessoa"})
                atualizacao.update(quadro=[nova], escritas=[nova])
            return Command(goto="controlador", update=atualizacao)
        return Command(goto="entregar", update={"escalonamentos": [registro], "encerrada": escolha == "encerrar"})

    def entregar(estado: EstadoCoordenador) -> dict:
        escritas = estado.get("escritas") or []
        tokens = sum(int((e.get("valor") or {}).get("tokens") or 0) for e in escritas if e.get("secao") == "custos")
        resultado = {"celula": celula.cartao.nome, "escritas": escritas, "trajetoria": estado.get("trajetoria") or [],
                     "revisoes": estado.get("revisoes") or [], "escalonamentos": estado.get("escalonamentos") or [],
                     "falha": estado.get("falha"), "encerrada": bool(estado.get("encerrada"))}
        # o líder não chama modelo: os tokens são dos membros e já estão nos custos que ele devolve
        return {"resultado": resultado, "uso": {"tokens": 0, "estimado": False, "tokens_membros": tokens},
                "messages": [AIMessage(content=json.dumps(resultado, ensure_ascii=False, default=str))]}

    g = StateGraph(EstadoCoordenador)
    g.add_node("receber_tarefa", receber_tarefa)
    g.add_node("controlador", controlador, destinations=("entregar", "escalar", "despachar_qualidade", *(f"delegar_{m}" for m in celula.membros)))
    for membro in celula.membros:
        g.add_node(f"delegar_{membro}", no_delegar(membro), destinations=("controlador", "perguntar", "entregar", "consenso"))
    g.add_node("perguntar", perguntar, destinations=("controlador", "perguntar", "entregar", "consenso"))
    g.add_node("despachar_qualidade", despachar_qualidade, destinations=tuple(f"delegar_{m}" for m in celula.paralelos))
    g.add_node("consenso", celula.consenso or (lambda estado: Command(goto="controlador")), destinations=("controlador",))
    g.add_node("escalar", escalar, destinations=("controlador", "entregar"))
    g.add_node("entregar", entregar)
    g.add_edge(START, "receber_tarefa")
    g.add_edge("receber_tarefa", "controlador")
    g.add_edge("entregar", END)
    return g
