"""Tech Lead como supervisor da fábrica: delega aos especialistas e compõe o resultado.

Fase 4: depois do Gerador, `despachar_qualidade` faz o fan-out (Send) para Revisor, QA e Segurança em paralelo;
`consenso` é o fan-in, com o consenso ponderado (grafo/consenso.py). Aprovado, segue para a Documentação.

    START -> classificar (Agent Router) --consulta--> atender_consulta (o Tech Lead ReAct da fase 1, subgrafo) -> END
                 |              +--sem capacidade--> fora_do_escopo -> END
                 +--demanda--> triagem --duplicada--> consolidar -> END
                                  |
                                  +--> roteador (controlador do Blackboard) --> delegar_<especialista> --> roteador ...
                                            |                            |
                                            |                            +--input-required--> perguntar_usuario --> roteador
                                            +--concluir--> consolidar -> END

- `classificar`: Agent Router da entrada (agentes/tech_lead/agent_router.py, F7.2). Um LLM extrai a intenção como
  ação e recurso; o grafo de capacidades dos Agent Cards diz quem atende. Pedido de implementar ou corrigir abre uma
  demanda nova e um quadro novo; consulta vai ao Tech Lead ReAct da fase 1; sem capacidade, a mensagem é recusada.
- `triagem`: busca chamados parecidos (issues e backlog) e decide se a demanda é duplicada.
- `roteador`: controlador do Blackboard (grafo/controle.py, F7.2). Sem LLM: seleciona as fontes de conhecimento com
  o gatilho ativo no quadro, faz esperar quem lê uma seção que outra elegível vai escrever e desempata pela
  prioridade do processo. O registro da rota guarda as elegíveis, as que esperaram e o motivo.
- `delegar_<especialista>`: monta a tarefa (só a fatia do quadro que o contrato do agente permite ler), envia pelo
  transporte (subgrafo local ou A2A) e grava o artefato na seção do agente no quadro.
- `perguntar_usuario`: quando um especialista pede um dado (input-required), o supervisor pausa com interrupt(),
  repassa a pergunta à pessoa e retoma o especialista com a resposta.
- `consolidar`: compõe a resposta final a partir do quadro (sem LLM: só o que os agentes produziram).
"""

from __future__ import annotations

import json
import logging
import operator
import os
import uuid
from typing import Annotated, Any, Literal, Optional, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, Send, interrupt
from pydantic import BaseModel, Field
from typing_extensions import NotRequired

from fabrica_agentica.a2a.transporte import COORDENADORES, ESPECIALISTAS, criar_transporte, modulo_do_agente
from fabrica_agentica.a2a.watchdog import Watchdog
from fabrica_agentica.agentes.base.agent_tool import AgentTool
from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import RespostaAgente, TarefaA2A
from fabrica_agentica.agentes.tech_lead import agent_router
from fabrica_agentica.agentes.tech_lead import triagem as triagem_busca
from fabrica_agentica.agentes.tech_lead.grafo import construir_grafo
from fabrica_agentica.config import criar_llm, texto_de
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas import repositorio
from fabrica_agentica.grafo import orcamento
from fabrica_agentica.grafo.consenso import calcular_consenso
from fabrica_agentica.grafo.controle import FonteConhecimento, selecionar
from fabrica_agentica.grafo.estado import HUMANO, LEITURAS, NOVO_QUADRO, QuadroFabrica, escrever_no_quadro, escrita, fatia_para, ler_quadro
from fabrica_agentica.mcp_servidores.cliente import ferramentas_de
from fabrica_agentica.memoria import store
from fabrica_agentica.observabilidade.rastreio import para_servidor

log = logging.getLogger(__name__)

CARTAO = CartaoAgente(
    nome="tech_lead",
    titulo="Tech Lead (supervisor)",
    descricao="Supervisor da AI Software Factory: faz a triagem da demanda, delega aos especialistas por A2A e compõe o resultado. Também responde consultas sobre backlog, normas e dependências.",
    skills=[
        Skill(id="atender_demanda", nome="Atender demanda", descricao="Da triagem à especificação, arquitetura, estimativa e código, coordenando os especialistas",
              atende=["implementar:funcionalidade", "corrigir:funcionalidade"]),
        Skill(id="atender_consulta", nome="Atender consulta", descricao="Capacidade de sprint, normas do manual, dependências e backlog (ReAct da fase 1)",
              atende=[f"{acao}:{recurso}" for acao in ("consultar", "verificar")
                      for recurso in ("backlog", "sprint", "funcionalidade", "norma", "dependencia")] + ["conversar:conversa"]),
    ],
    secao_quadro="demanda",
)

PRE_REQUISITOS = {"requisitos": [], "arquiteto": ["especificacao"], "estimador": ["especificacao"],
                  "gerador": ["especificacao", "arquitetura"]}
PLANEJAMENTO = ["requisitos", "arquiteto", "estimador"]
QUALIDADE = {"revisor": "revisar_diff", "qa": "executar_testes", "seguranca": "auditar_seguranca"}  # em paralelo (fan-out)
ROTEAVEIS = [*PLANEJAMENTO, "aprovacao_plano", "gerador", "qualidade", "documentacao", "avaliador_auditor", "autorizacao_entrega", "entrega"]
PASSOS_HUMANOS = {"aprovacao_plano": "aprovar_plano", "autorizacao_entrega": "autorizar_entrega"}  # passo -> nó com interrupt()
LIMITE_ITERACOES = 3  # rodadas Gerador -> qualidade antes de escalar ao humano
LIMITE_DELEGACOES = 16


def _fonte(nome: str, le, escreve, prioridade: int) -> FonteConhecimento:
    return FonteConhecimento(nome, frozenset(le), frozenset(escreve), prioridade)


# Fontes de conhecimento do quadro (F7.2): o gatilho de cada uma é `executavel(nome, situacao)`; a prioridade é a
# ordem do processo e só desempata. Os passos humanos (H1 e H2) também são fontes: escrevem em "aprovacoes".
FONTES = [
    _fonte("requisitos", LEITURAS["requisitos"], {"especificacao"}, 1),
    _fonte("arquiteto", LEITURAS["arquiteto"], {"arquitetura"}, 2),
    _fonte("estimador", LEITURAS["estimador"], {"estimativa"}, 3),
    _fonte("aprovacao_plano", {"especificacao", "arquitetura", "estimativa"}, {"aprovacoes"}, 4),
    _fonte("gerador", LEITURAS["gerador"], {"codigo"}, 5),
    _fonte("qualidade", LEITURAS["revisor"] | LEITURAS["qa"] | LEITURAS["seguranca"], {"pareceres", "consenso"}, 6),
    _fonte("documentacao", LEITURAS["documentacao"], {"documentacao"}, 7),
    _fonte("avaliador_auditor", LEITURAS["avaliador_auditor"], {"auditoria"}, 8),
    _fonte("autorizacao_entrega", {"auditoria", "codigo", "documentacao", "consenso"}, {"aprovacoes"}, 9),
    _fonte("entrega", LEITURAS["entrega"], {"entrega"}, 10),
]

# Versão hierárquica (F7.5, seção 2.4 do plano): o Tech Lead coordena 5 subordinados, cada um chamado por um AgentTool.
SUBORDINADOS = ["lider_planejamento", "lider_engenharia", "documentacao", "avaliador_auditor", "entrega"]
FONTES_HIERARQUICAS = [
    _fonte("lider_planejamento", LEITURAS["lider_planejamento"], {"especificacao", "arquitetura", "estimativa"}, 1),
    _fonte("aprovacao_plano", {"especificacao", "arquitetura", "estimativa"}, {"aprovacoes"}, 2),
    _fonte("lider_engenharia", LEITURAS["lider_engenharia"], {"codigo", "pareceres", "consenso"}, 3),
    _fonte("documentacao", LEITURAS["documentacao"], {"documentacao"}, 4),
    _fonte("avaliador_auditor", LEITURAS["avaliador_auditor"], {"auditoria"}, 5),
    _fonte("autorizacao_entrega", {"auditoria", "codigo", "documentacao", "consenso"}, {"aprovacoes"}, 6),
    _fonte("entrega", LEITURAS["entrega"], {"entrega"}, 7),
]


class EstadoSupervisor(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    quadro: NotRequired[Annotated[dict, escrever_no_quadro]]
    demanda_id: NotRequired[str]
    intencao: NotRequired[str]
    entidades: NotRequired[dict]
    rotas: NotRequired[Annotated[list[dict], operator.add]]
    pendente: NotRequired[Optional[dict]]
    revisoes: NotRequired[Annotated[list[dict], operator.add]]  # uma entrada por consenso de qualidade (laço de reflexão)
    escalonamentos: NotRequired[Annotated[list[dict], operator.add]]
    limite_iteracoes: NotRequired[int]
    paralelo: NotRequired[bool]  # só na carga do Send (fan-out da qualidade); nunca gravado no estado
    saida: NotRequired[dict]  # saída estruturada final (EntregaFabrica), escrita só pelo consolidar
    orcamento: NotRequired[dict]  # limites de tokens e tempo da demanda (ampliados só pela pessoa)
    entrada: NotRequired[dict]  # decisão do Agent Router da entrada: ação, recurso, agente, skill e motivo (F7.2)
    falha: NotRequired[Optional[dict]]  # especialista que falhou mesmo com o watchdog, à espera da decisão da pessoa (F7.3)
    celulas: NotRequired[Annotated[list[dict], operator.add]]  # versão hierárquica (F7.5): a trajetória de cada célula


class TermosBusca(BaseModel):
    termos: list[str] = Field(description="1 a 3 termos curtos (uma ou duas palavras) para achar chamados parecidos, ex.: 'estorno'")


class Triagem(BaseModel):
    duplicada: bool = Field(description="true só se já existe chamado aberto que cobre a mesma demanda")
    chamados_relacionados: list[str] = Field(description="Issues ou histórias relacionadas, com número e título")
    justificativa: str


def _quadro(estado: EstadoSupervisor) -> QuadroFabrica:
    return ler_quadro(estado.get("quadro"))


def _ultima_pergunta(estado: EstadoSupervisor) -> str:
    return next((texto_de(m) for m in reversed(estado["messages"]) if isinstance(m, HumanMessage)), "")


def _cartoes() -> dict:
    return {nome: modulo_do_agente(nome).CARTAO for nome in [*ESPECIALISTAS, *COORDENADORES]}


def _preenchidas(quadro: QuadroFabrica) -> list[str]:
    return [s for s in ("especificacao", "arquitetura", "estimativa", "codigo") if getattr(quadro, s)]


def _da_demanda(estado: EstadoSupervisor, chave: str) -> list[dict]:
    return [r for r in estado.get(chave) or [] if r.get("demanda_id") == estado.get("demanda_id")]


def _ultima_aprovacao(q: QuadroFabrica, tipo: str) -> Optional[dict]:
    return next((a for a in reversed(q.aprovacoes) if a.get("tipo") == tipo), None)


def _tem_repositorio(q: QuadroFabrica) -> bool:
    """O projeto pode chegar depois da classificação, na resposta a uma pergunta do Requisitos (achado na demonstração
    A2A da F7.5): sem isto, a demanda nunca chegava ao Gerador, nas duas versões."""
    if (q.demanda or {}).get("tem_repositorio"):
        return True
    projeto = (q.especificacao or {}).get("projeto")
    return bool(projeto and repositorio.pasta_do_projeto(projeto))


def situacao(estado: EstadoSupervisor) -> dict:
    """O que o roteador precisa saber, tirado do quadro e do registro de rotas da demanda atual."""
    q = _quadro(estado)
    visitados = [r["agente"] for r in _da_demanda(estado, "rotas") if r.get("agente")]
    secoes = [h.secao for h in q.historico]
    ultima = lambda secao: max((i for i, s in enumerate(secoes) if s == secao), default=-1)  # noqa: E731
    ultimo_codigo = ultima("codigo")
    revisado = ultimo_codigo >= 0 and ultima("consenso") > ultimo_codigo
    decisao = (q.consenso or {}).get("decisao") if revisado else None
    documentado = ultimo_codigo >= 0 and ultima("documentacao") > ultimo_codigo
    plano = _ultima_aprovacao(q, "plano")
    auditorias = secoes.count("auditoria")
    referencia = max(ultimo_codigo, ultima("documentacao"))
    autorizacao = _ultima_aprovacao(q, "autorizacao_entrega")
    return {
        "preenchidas": _preenchidas(q),
        "ja_atuaram": visitados,
        "tem_repositorio": _tem_repositorio(q),
        "iteracao": visitados.count("gerador"),
        "limite_iteracoes": estado.get("limite_iteracoes") or LIMITE_ITERACOES,
        "codigo_revisado": revisado,
        "decisao_consenso": decisao,
        "codigo_aprovado": (decisao == "aprovar") if revisado else None,
        "documentado": documentado,
        "aceito_com_ressalvas": any(e.get("escolha") == "aceitar" for e in _da_demanda(estado, "escalonamentos")),
        "plano": (plano or {}).get("decisao"),
        "auditado": auditorias > 0 and ultima("auditoria") > referencia,
        "entrega_autorizada": (autorizacao or {}).get("decisao") if autorizacao and autorizacao.get("auditoria_n") == auditorias else None,
        "entregue": ultima("entrega") >= 0,
        "gasto": orcamento.gasto(q.custos),
        "orcamento_estourado": orcamento.estouro(orcamento.gasto(q.custos), estado.get("orcamento") or orcamento.limites_padrao()),
    }


def executavel(agente: str, s: dict) -> bool:
    """Se o passo pode acontecer agora. É também o guardrail do Agent Router."""
    tem = lambda secao: secao in s["preenchidas"]  # noqa: E731
    plano_ok = s["plano"] in ("aprovar", "editar")
    codigo_liberado = bool(s["codigo_aprovado"]) or s["aceito_com_ressalvas"]
    if agente == "concluir":
        # só se conclui com a entrega feita, ou com o plano ou a entrega recusados pela pessoa
        return s["entregue"] or s["plano"] == "rejeitar" or s["entrega_autorizada"] == "rejeitar"
    if agente in PLANEJAMENTO:
        return agente not in s["ja_atuaram"] and all(tem(p) for p in PRE_REQUISITOS[agente])
    if agente == "aprovacao_plano":
        return tem("especificacao") and tem("estimativa") and s["plano"] is None
    if agente == "gerador":
        if not s["tem_repositorio"] or not plano_ok or not all(tem(p) for p in PRE_REQUISITOS["gerador"]):
            return False
        if s["iteracao"] == 0:
            return True
        return bool(s["codigo_revisado"]) and s["decisao_consenso"] == "ajustar" and s["iteracao"] < s["limite_iteracoes"]
    if agente == "qualidade":
        return tem("codigo") and not s["codigo_revisado"]
    if agente == "documentacao":
        return codigo_liberado and not s["documentado"]
    if agente == "avaliador_auditor":
        pronto = (tem("codigo") and s["documentado"]) if s["tem_repositorio"] else plano_ok
        return pronto and not s["auditado"]
    if agente == "autorizacao_entrega":
        return s["auditado"] and s["entrega_autorizada"] is None
    if agente == "entrega":
        return s["entrega_autorizada"] == "autorizar" and not s["entregue"]
    return False


def precisa_escalar(s: dict) -> bool:
    if "codigo" not in s["preenchidas"] or not s["codigo_revisado"] or s["aceito_com_ressalvas"]:
        return False
    return s["decisao_consenso"] == "indeciso" or (s["decisao_consenso"] == "ajustar" and s["iteracao"] >= s["limite_iteracoes"])


def executavel_hierarquico(agente: str, s: dict) -> bool:
    """Gatilhos das fontes do Tech Lead na versão hierárquica: as células entram uma vez; o resto é como na versão 1."""
    tem = lambda secao: secao in s["preenchidas"]  # noqa: E731
    if agente == "lider_planejamento":
        return agente not in s["ja_atuaram"] and not (tem("especificacao") and tem("estimativa"))
    if agente == "lider_engenharia":
        return (s["tem_repositorio"] and s["plano"] in ("aprovar", "editar") and tem("especificacao") and tem("arquitetura")
                and agente not in s["ja_atuaram"])
    if agente in ("aprovacao_plano", "documentacao", "avaliador_auditor", "autorizacao_entrega", "entrega", "concluir"):
        return executavel(agente, s)
    return False


def proximo_padrao(s: dict) -> str:
    """O próximo passo pelo controlador do quadro (F7.2)."""
    return selecionar(FONTES, executavel, s).escolhido


def skill_para(agente: str, s: dict, sugerida: str, cartoes: dict) -> str:
    if agente == "gerador":
        return "implementar_spec" if s["iteracao"] == 0 else "aplicar_ajustes"
    if agente == "qualidade":
        return "+".join(QUALIDADE.values())
    if agente in PASSOS_HUMANOS:
        return "interrupt"
    if agente == "avaliador_auditor":
        return "auditar_fidelidade"
    ids = [sk.id for sk in cartoes[agente].skills]
    return sugerida if sugerida in ids else ids[0]


# ------------------------------------------------------------------------------------- nós
def no_classificar(estado: EstadoSupervisor) -> Command:
    """Agent Router da entrada (F7.2): intenção como (ação, recurso) e destino pelo grafo de capacidades."""
    pergunta = _ultima_pergunta(estado)
    rota = agent_router.rotear(pergunta, [CARTAO, *_cartoes().values()], estado.get("entidades") or {})
    entrada = {"acao": rota.intencao.acao, "recurso": rota.intencao.recurso, "agente": rota.agente, "skill": rota.skill, "motivo": rota.motivo}
    if not rota.suportada:
        return Command(goto="fora_do_escopo", update={"entrada": entrada, "entidades": rota.entidades})
    if rota.skill != "atender_demanda":
        return Command(goto="atender_consulta", update={"intencao": rota.intencao_legada, "entidades": rota.entidades, "entrada": entrada})
    entidades = rota.entidades
    # demanda nova: o projeto vem da própria mensagem, nunca de uma demanda anterior da conversa (se faltar, o Requisitos pergunta)
    projeto = rota.intencao.projeto or roteiro.extrair_projeto(pergunta)
    demanda_id = uuid.uuid4().hex[:12]
    demanda = {"demanda_id": demanda_id, "texto": pergunta, "projeto": projeto, "intencao": {"acao": rota.intencao.acao, "recurso": rota.intencao.recurso},
               "tem_repositorio": bool(repositorio.pasta_do_projeto(projeto))}
    return Command(goto="triagem", update={
        "intencao": rota.intencao_legada, "entidades": entidades, "demanda_id": demanda_id, "pendente": None, "entrada": entrada,
        # demanda nova: quadro novo e a seção da demanda, na mesma atualização
        "quadro": [NOVO_QUADRO, escrita("tech_lead", "demanda", demanda)],
    })


def no_triagem(estado: EstadoSupervisor) -> Command:
    quadro = _quadro(estado)
    demanda = quadro.demanda or {}
    termos = criar_llm("auxiliar").with_structured_output(TermosBusca, method="json_schema").invoke(
        f"Extraia de 1 a 3 termos curtos para procurar chamados parecidos com esta demanda.\n\nDEMANDA: {demanda.get('texto', '')}\n\n"
    ).termos[:3]
    achados = []
    # MCP ou direto. F7.4: as ferramentas do próprio Tech Lead também ganham uma nova tentativa (na fase 6, duas demandas
    # morreram inteiras num timeout da triagem, fora do alcance do watchdog, que cobre só as chamadas a especialistas)
    buscar_issues, consultar_sql = (f.with_retry(stop_after_attempt=2, retry_if_exception_type=(TimeoutError, ConnectionError, OSError))
                                    for f in ferramentas_de(["buscar_issues_github", "consultar_backlog_sql"]))
    anteriores = _recordar_demandas(demanda.get("projeto"))
    if anteriores:
        achados.append({"fonte": "memoria_longo_prazo", "termo": demanda.get("projeto"), "resultado": json.dumps(anteriores, ensure_ascii=False)[:1500]})
    for termo in termos:
        achados.append({"fonte": "github", "termo": termo, "resultado": buscar_issues.invoke({"termo": termo})[:1500]})
    # backlog: uma busca por PALAVRA (do pedido e dos termos), no projeto da demanda; ver agentes/tech_lead/triagem.py (F6.8)
    palavras = triagem_busca.palavras_de_busca(demanda.get("texto", ""), termos)
    sql = triagem_busca.consulta_duplicidade(palavras, demanda.get("projeto"))
    if sql:
        achados.append({"fonte": "backlog", "termo": ", ".join(palavras), "resultado": consultar_sql.invoke({"consulta_sql": sql})[:2000]})
    triagem = criar_llm("auxiliar").with_structured_output(Triagem, method="json_schema").invoke(
        "Você faz a triagem de demandas do Tech Lead. Com os chamados encontrados, diga se a demanda já está coberta por "
        "um chamado aberto (duplicada) e liste os relacionados. Seja conservador: só é duplicada se o chamado cobrir a mesma "
        f"coisa.\n\nDEMANDA: {demanda.get('texto', '')}\n\nCHAMADOS ENCONTRADOS:\n{json.dumps(achados, ensure_ascii=False)}\n\n"
    )
    dados = triagem.model_dump() | {"termos": termos, "palavras_backlog": palavras, "demandas_anteriores": [a.get("demanda_id") for a in anteriores]}
    return Command(goto="consolidar" if triagem.duplicada else "roteador", update={"quadro": [escrita("tech_lead", "triagem", dados)]})


def no_roteador(estado: EstadoSupervisor) -> Command:
    """Controlador do Blackboard (F7.2): orçamento, escalonamento e limite primeiro; depois, a seleção pelo quadro."""
    return _rotear(estado, FONTES, executavel, escalar_qualidade=True)


def no_roteador_hierarquico(estado: EstadoSupervisor) -> Command:
    """O mesmo controlador, com as 5 fontes da versão hierárquica. O laço de qualidade e o escalonamento dele ficam na
    célula de engenharia, não no Tech Lead."""
    return _rotear(estado, FONTES_HIERARQUICAS, executavel_hierarquico, escalar_qualidade=False)


def _rotear(estado: EstadoSupervisor, fontes, gatilho, escalar_qualidade: bool) -> Command:
    s = situacao(estado)
    demanda_id = estado.get("demanda_id")
    if s["orcamento_estourado"] and not s["entregue"]:
        rota = {"demanda_id": demanda_id, "agente": None, "decisao": "orcamento", "skill": "", "sugerido": None, "corrigida": True,
                "justificativa": f"orçamento da demanda estourado ({s['orcamento_estourado']})"}
        return Command(goto="decidir_orcamento", update={"rotas": [rota]})
    if escalar_qualidade and precisa_escalar(s):
        rota = {"demanda_id": demanda_id, "agente": None, "decisao": "escalar", "skill": "", "sugerido": None, "corrigida": False,
                "justificativa": f"consenso '{s['decisao_consenso']}' na iteração {s['iteracao']} (limite {s['limite_iteracoes']})"}
        return Command(goto="escalar_humano", update={"rotas": [rota]})
    if len(s["ja_atuaram"]) >= LIMITE_DELEGACOES:
        rota = {"demanda_id": demanda_id, "agente": None, "decisao": "concluir", "skill": "", "sugerido": None, "corrigida": True,
                "justificativa": "limite de delegações atingido"}
        return Command(goto="consolidar", update={"rotas": [rota]})
    selecao = selecionar(fontes, gatilho, s)
    escolhido = selecao.escolhido
    skill = "" if escolhido == "concluir" else skill_para(escolhido, s, "", _cartoes())
    rota = {"demanda_id": demanda_id, "agente": None if escolhido == "concluir" else escolhido, "decisao": escolhido,
            "skill": skill, "iteracao": s["iteracao"], "controle": "blackboard", **selecao.registro()}
    destino = {"concluir": "consolidar", "qualidade": "despachar_qualidade", **PASSOS_HUMANOS}.get(escolhido, f"delegar_{escolhido}")
    return Command(goto=destino, update={"rotas": [rota]})


def _aplicar_resposta(resposta: RespostaAgente, cartao, paralelo: bool = False) -> Command:
    custo = escrita(resposta.agente, "custos", {"agente": resposta.agente, "duracao_s": resposta.duracao_s, "transporte": resposta.transporte,
                                                "estado": resposta.estado, "tokens": resposta.tokens, "tokens_estimados": resposta.tokens_estimados,
                                                "tentativas": len(resposta.tentativas) or 1,
                                                **({"watchdog": resposta.tentativas} if len(resposta.tentativas) > 1 or resposta.estado == "failed" else {}),
                                                **({"erro": (resposta.erro or "")[:500]} if resposta.estado == "failed" else {})})
    if paralelo:
        # ramo do fan-out: não escreve chaves sem reducer (ex.: "pendente"), e todos convergem no consenso
        atualizacao: dict = {"quadro": [custo]}
        if resposta.estado == "completed":
            atualizacao["quadro"] = [escrita(resposta.agente, cartao.secao_quadro, resposta.artefato), custo]
        else:
            atualizacao["messages"] = [AIMessage(content=f"O agente {cartao.titulo} não entregou parecer: {resposta.erro or resposta.pergunta}")]
        return Command(goto="consenso", update=atualizacao)
    if resposta.estado == "input-required":
        pendente = {"agente": resposta.agente, "pergunta": resposta.pergunta, "context_id": resposta.context_id, "task_id": resposta.task_id}
        return Command(goto="perguntar_usuario", update={"pendente": pendente, "quadro": [custo]})
    if resposta.estado == "failed":
        # Estratégia de Escalada Adiada (F7.3): o watchdog já tentou de novo; agora a decisão é da pessoa, com o histórico
        falha = {"agente": resposta.agente, "erro": (resposta.erro or "")[:500], "tentativas": resposta.tentativas}
        aviso = AIMessage(content=f"O agente {cartao.titulo} falhou: {resposta.erro}")
        return Command(goto="escalar_falha", update={"pendente": None, "falha": falha, "quadro": [custo], "messages": [aviso]})
    artefato = escrita(resposta.agente, cartao.secao_quadro, resposta.artefato)
    return Command(goto="roteador", update={"pendente": None, "quadro": [artefato, custo]})


def _aplicar_resposta_hierarquica(resposta: RespostaAgente, cartao, estado: EstadoSupervisor) -> Command:
    """F7.5: a resposta de um subordinado do Tech Lead. Agentes simples, como na versão 1. Um líder de célula devolve as
    escritas dos membros (o quadro confere a permissão de cada uma), os custos de cada membro, as rodadas de qualidade e
    os escalonamentos da célula, e, se um membro falhou mesmo com o watchdog, a falha junto com o que ficou pronto."""
    if resposta.agente not in COORDENADORES:
        return _aplicar_resposta(resposta, cartao)
    demanda_id = estado.get("demanda_id")
    custo = escrita(resposta.agente, "custos", {"agente": resposta.agente, "coordenador": True, "duracao_s": resposta.duracao_s,
                                                "transporte": resposta.transporte, "estado": resposta.estado, "tokens": 0,
                                                "tentativas": len(resposta.tentativas) or 1,
                                                **({"erro": (resposta.erro or "")[:500]} if resposta.estado == "failed" else {})})
    if resposta.estado == "input-required":
        pendente = {"agente": resposta.agente, "pergunta": resposta.pergunta, "pedido": resposta.pedido,
                    "context_id": resposta.context_id, "task_id": resposta.task_id}
        return Command(goto="perguntar_usuario", update={"pendente": pendente, "quadro": [custo]})
    if resposta.estado == "failed":
        falha = {"agente": resposta.agente, "erro": (resposta.erro or "")[:500], "tentativas": resposta.tentativas}
        return Command(goto="escalar_falha", update={"pendente": None, "falha": falha, "quadro": [custo],
                                                     "messages": [AIMessage(content=f"O {cartao.titulo} falhou: {resposta.erro}")]})
    r = resposta.artefato or {}
    atualizacao: dict = {
        "pendente": None, "quadro": [*(r.get("escritas") or []), custo],
        "revisoes": [{**x, "demanda_id": demanda_id} for x in r.get("revisoes") or []],
        "escalonamentos": [{**x, "demanda_id": demanda_id} for x in r.get("escalonamentos") or []],
        "celulas": [{"demanda_id": demanda_id, "celula": resposta.agente, "trajetoria": r.get("trajetoria") or []}],
    }
    if r.get("falha"):
        membro = r["falha"].get("agente")
        atualizacao["falha"] = {"agente": resposta.agente, "membro": membro, "erro": f"{membro}: {r['falha'].get('erro')}",
                                "tentativas": r["falha"].get("tentativas") or []}
        atualizacao["messages"] = [AIMessage(content=f"Na célula {cartao.titulo}, o agente {membro} falhou: {r['falha'].get('erro')}")]
        return Command(goto="escalar_falha", update=atualizacao)
    return Command(goto="consolidar" if r.get("encerrada") else "roteador", update=atualizacao)


def _no_delegar_por_agent_tool(agente: str, obter_transporte):
    """F7.5: o Tech Lead chama cada subordinado por um AgentTool (esquema de entrada tirado do Agent Card, watchdog
    no transporte), não por um nó com o transporte direto."""
    def delegar(estado: EstadoSupervisor) -> Command:
        quadro = _quadro(estado)
        ferramenta = AgentTool(modulo_do_agente(agente).CARTAO, obter_transporte)
        rota = (estado.get("rotas") or [{}])[-1]
        skill = rota.get("skill") or ferramenta.cartao.skills[0].id
        entradas = fatia_para(quadro, agente)
        if agente == "lider_engenharia":
            entradas["limite_iteracoes"] = estado.get("limite_iteracoes") or LIMITE_ITERACOES
        rodadas = sum(1 for e in _da_demanda(estado, "escalonamentos") if e.get("agente") == agente and e.get("escolha") == "tentar_de_novo")
        instrucao = f"Skill {skill}. Demanda: {(quadro.demanda or {}).get('texto', '')}"
        escritor = get_stream_writer()
        resposta = ferramenta.chamar(estado["demanda_id"], skill, instrucao, entradas, tentativa=1 + 10 * rodadas,
                                     ao_evento=lambda ev: escritor({"agente": agente, **ev}))
        return _aplicar_resposta_hierarquica(resposta, ferramenta.cartao, estado)

    return delegar


def _no_perguntar_usuario_hierarquico(obter_transporte):
    """O pedido de um membro de célula (pergunta ou escalonamento) chega pelo líder; a resposta volta pelo líder."""
    def perguntar(estado: EstadoSupervisor) -> Command:
        pendente = estado["pendente"]
        base = {"tipo": "pergunta_de_especialista", "agente": pendente["agente"], "pergunta": pendente["pergunta"]}
        resposta = interrupt({**base, **(pendente.get("pedido") or {})})
        cartao = modulo_do_agente(pendente["agente"]).CARTAO
        if str(resposta).strip().lower() in ("__cancelar__", "cancelar"):
            aviso = AIMessage(content=f"Demanda cancelada pela pessoa enquanto {cartao.titulo} aguardava uma resposta.")
            return Command(goto="consolidar", update={"pendente": None, "messages": [aviso]})
        escritor = get_stream_writer()
        retomada = obter_transporte().retomar(pendente["agente"], resposta, context_id=pendente["context_id"], task_id=pendente.get("task_id"),
                                              ao_evento=lambda ev: escritor({"agente": pendente["agente"], **ev}))
        comando = _aplicar_resposta_hierarquica(retomada, cartao, estado)
        pedido = pendente.get("pedido") or {}
        texto = pendente.get("pergunta") or pedido.get("motivo") or pedido.get("tipo", "")
        conversa = [AIMessage(content=f"[{cartao.titulo}] {texto}"), HumanMessage(content=str(resposta))]
        return Command(goto=comando.goto, update={**comando.update, "messages": [*comando.update.get("messages", []), *conversa]})

    return perguntar


def achados_para_instrucao(quadro: QuadroFabrica, iteracao: int) -> str:
    """A crítica da rodada anterior, em texto, para a tarefa aplicar_ajustes do Gerador."""
    consenso = quadro.consenso or {}
    revisor, qa, seguranca = (quadro.pareceres.get(a) or {} for a in QUALIDADE)
    linhas = [f"CONSENSO DA QUALIDADE (iteração {iteracao - 1}): {consenso.get('decisao', '?')} — {consenso.get('motivo', '')}",
              "ACHADOS A CORRIGIR (mais graves primeiro):"]
    ordem = {"bloqueante": 0, "critica": 0, "alta": 1, "importante": 1, "media": 2, "sugestao": 3, "baixa": 3}
    for a in sorted(revisor.get("achados") or [], key=lambda a: ordem.get(a.get("severidade"), 4)):
        local = f"{a.get('arquivo')}" + (f":{a['linha']}" if a.get("linha") else "")
        linhas.append(f"- [Revisor/{a.get('severidade')}] {local} ({a.get('regra')}): {a.get('descricao')} → {a.get('correcao_sugerida')}")
    for f in qa.get("falhas_suite") or []:
        linhas.append(f"- [QA/teste da suíte falhando] {f.get('teste')}: {f.get('erro')}")
    for f in qa.get("falhas") or []:
        linhas.append(f"- [QA/{f.get('provavel_causa')}] {f.get('teste')}: {f.get('descricao')}")
    for c in qa.get("criterios_descobertos") or []:
        linhas.append(f"- [QA/critério sem cobertura] {c}")
    for a in sorted(seguranca.get("achados") or [], key=lambda a: ordem.get(a.get("severidade"), 4)):
        linhas.append(f"- [Segurança/{a.get('severidade')}] {a.get('arquivo')}: {a.get('descricao')} → {a.get('correcao')}")
    if qa.get("testes_qa"):
        linhas.append("TESTES DO QA (reproduza no projeto os que revelam defeito):")
        linhas += [f"--- {nome}\n{conteudo[:3000]}" for nome, conteudo in qa["testes_qa"].items()]
    return "\n".join(linhas)


def _no_delegar(agente: str, obter_transporte):
    def delegar(estado: EstadoSupervisor) -> Command:
        quadro = _quadro(estado)
        cartao = modulo_do_agente(agente).CARTAO
        paralelo = bool(estado.get("paralelo"))
        rota = (estado.get("rotas") or [{}])[-1]
        skill = QUALIDADE[agente] if paralelo else (rota.get("skill") or cartao.skills[0].id)
        entradas = fatia_para(quadro, agente)
        iteracao = situacao(estado)["iteracao"]
        if agente == "gerador" or agente in QUALIDADE:
            entradas["iteracao"] = iteracao  # o roteador já registrou o Gerador desta rodada
        # nova rodada pedida pela pessoa depois de uma falha: as tentativas continuam a numeração, em threads novas
        rodadas = sum(1 for e in _da_demanda(estado, "escalonamentos") if e.get("agente") == agente and e.get("escolha") == "tentar_de_novo")
        tarefa = TarefaA2A(demanda_id=estado["demanda_id"], skill=skill, entradas=entradas, tentativa=1 + 10 * rodadas)
        instrucao = f"Skill {skill}. Demanda: {(quadro.demanda or {}).get('texto', '')}"
        if skill == "aplicar_ajustes":
            # a crítica vai também no texto da instrução, não só aninhada no JSON da tarefa
            instrucao += "\n\n" + achados_para_instrucao(quadro, iteracao)
        escritor = get_stream_writer()  # eventos internos do especialista sobem pelo stream "custom" do supervisor
        resposta = obter_transporte().enviar(agente, instrucao, tarefa, ao_evento=lambda ev: escritor({"agente": agente, **ev}))
        return _aplicar_resposta(resposta, cartao, paralelo=paralelo)

    return delegar


def no_despachar_qualidade(estado: EstadoSupervisor) -> Command:
    """Fan-out: Revisor, QA e Segurança avaliam o mesmo commit em paralelo (Send); o fan-in é o nó consenso."""
    carga = {**estado, "paralelo": True}
    return Command(goto=[Send(f"delegar_{agente}", carga) for agente in QUALIDADE])


def no_consenso(estado: EstadoSupervisor) -> Command:
    """Fan-in: junta os três pareceres desta iteração e decide pelo consenso ponderado (grafo/consenso.py)."""
    s = situacao(estado)
    q = _quadro(estado)
    iteracao = s["iteracao"]
    atuais = {a: p for a, p in q.pareceres.items() if a in QUALIDADE and p.get("iteracao") == iteracao}
    resultado = calcular_consenso(atuais, iteracao)
    revisor, qa, seguranca = (atuais.get(a) or {} for a in QUALIDADE)
    registro = {"demanda_id": estado.get("demanda_id"), "iteracao": iteracao, "decisao": resultado["decisao"], "placar": resultado["placar"],
                "aprovado": resultado["decisao"] == "aprovar", "portoes": resultado["portoes_objetivos"],
                "bloqueantes": revisor.get("bloqueantes"), "lint_erros": (revisor.get("lint") or {}).get("erros"),
                "aprovacao_corrigida_pelo_lint": revisor.get("aprovacao_corrigida_pelo_lint"),
                "testes": qa.get("execucao"), "veto_seguranca": seguranca.get("veto"), "commit": (q.codigo or {}).get("commit"),
                "votos": resultado["votos"]}  # voto e confiança de cada agente por rodada: insumo da calibração dos pesos (F6.7)
    if resultado["decisao"] != "aprovar":
        registro["licoes"] = licoes_da_rodada(revisor, qa, seguranca)
    return Command(goto="roteador", update={"quadro": [escrita("tech_lead", "consenso", resultado)], "revisoes": [registro]})


def _responsavel(resposta: Any) -> str:
    return (resposta.get("responsavel") if isinstance(resposta, dict) else None) or "pessoa usuária"


def _decisao(resposta: Any, padrao: str) -> str:
    valor = resposta.get("decisao") if isinstance(resposta, dict) else resposta
    return str(valor or padrao).strip().lower()


def no_aprovar_plano(estado: EstadoSupervisor) -> Command:
    """H1 (interrupt e resume): a pessoa aprova, edita ou rejeita o plano e a alocação antes de qualquer código."""
    q = _quadro(estado)
    plano = (q.especificacao or {}).get("plano") or {}
    estimativa = q.estimativa or {}
    resposta = interrupt({
        "tipo": "aprovacao_plano", "modalidade": "interrupt e resume",
        "projeto": (q.especificacao or {}).get("projeto"), "epico": plano.get("epico"),
        "historias": [{"titulo": h.get("titulo"), "pontos": h.get("pontos")} for h in plano.get("historias") or []],
        "arquitetura": (q.arquitetura or {}).get("titulo"),
        "estimativa": {k: estimativa.get(k) for k in ("total_pontos", "saldo_disponivel", "cabe_na_sprint", "sprint_alvo", "recomendacao")},
        "alocacoes": estimativa.get("alocacoes") or [],
        "opcoes": ["aprovar", "editar", "rejeitar"],
    })
    decisao = _decisao(resposta, "aprovar")
    if decisao not in ("aprovar", "editar", "rejeitar"):
        decisao = "rejeitar"  # resposta fora das opções não libera código
    registro = {"tipo": "plano", "decisao": decisao, "responsavel": _responsavel(resposta),
                "observacoes": resposta.get("observacoes", "") if isinstance(resposta, dict) else "",
                "edicoes": resposta.get("edicoes") if isinstance(resposta, dict) else None}
    conversa = [AIMessage(content="[Tech Lead] Plano e alocação aguardando sua aprovação (H1)."), HumanMessage(content=f"Plano: {decisao}")]
    return Command(goto="consolidar" if decisao == "rejeitar" else "roteador",
                   update={"quadro": [escrita(HUMANO, "aprovacoes", registro)], "messages": conversa})


def no_autorizar_entrega(estado: EstadoSupervisor) -> Command:
    """H2 (authorize): a pessoa autoriza a ação com efeito colateral (push, PR, backlog), vendo a auditoria de fidelidade."""
    q = _quadro(estado)
    auditoria = q.auditoria or {}
    codigo = q.codigo or {}
    resposta = interrupt({
        "tipo": "autorizacao_entrega", "modalidade": "authorize",
        "acoes": (["publicar a branch e abrir o pull request"] if codigo else []) + ["registrar as histórias no backlog e abrir as issues"],
        "auditoria": {"fiel": auditoria.get("fiel"), "cumpridas": auditoria.get("cumpridas"), "total": auditoria.get("total"),
                      "descumpridas": [i for i in auditoria.get("instrucoes") or [] if i.get("cumprida") is False],
                      "sem_evidencia": [i for i in auditoria.get("instrucoes") or [] if i.get("cumprida") is None]},
        "pr": {"titulo": (q.documentacao or {}).get("titulo_pr"), "branch": codigo.get("branch"), "arquivos": codigo.get("arquivos_alterados")},
        "consenso": {k: (q.consenso or {}).get(k) for k in ("decisao", "placar")},
        "exige_justificativa_para_autorizar": not auditoria.get("fiel"),
        "opcoes": ["autorizar", "rejeitar"],
    })
    decisao = _decisao(resposta, "rejeitar")
    decisao = decisao if decisao in ("autorizar", "rejeitar") else "rejeitar"
    motivo = (resposta.get("motivo") or "").strip() if isinstance(resposta, dict) else ""
    if decisao == "autorizar" and not auditoria.get("fiel") and not motivo:
        # autorizar contra a auditoria é permitido, mas não por omissão: sem justificativa, vale como rejeição
        decisao, motivo = "rejeitar", "autorização sem justificativa para uma auditoria não fiel"
    registro = {"tipo": "autorizacao_entrega", "decisao": decisao, "responsavel": _responsavel(resposta),
                "motivo": motivo,
                "auditoria_n": [h.secao for h in q.historico].count("auditoria"), "auditoria_fiel": auditoria.get("fiel")}
    conversa = [AIMessage(content="[Tech Lead] Entrega aguardando sua autorização (H2)."), HumanMessage(content=f"Entrega: {decisao}")]
    return Command(goto="roteador" if decisao == "autorizar" else "consolidar",
                   update={"quadro": [escrita(HUMANO, "aprovacoes", registro)], "messages": conversa})


def no_escalar_humano(estado: EstadoSupervisor) -> Command:
    """Limite de iterações sem aprovação: a decisão sobe para a pessoa (fallback humano)."""
    s = situacao(estado)
    q = _quadro(estado)
    consenso = q.consenso or {}
    revisor = q.pareceres.get("revisor") or {}
    bloqueantes = consenso.get("portoes_objetivos", []) + [f"{a.get('arquivo')}: {a.get('descricao')}" for a in revisor.get("achados") or []
                                                           if a.get("severidade") == "bloqueante"]
    motivo = (f"Consenso '{consenso.get('decisao')}' na iteração {s['iteracao']} (placar {consenso.get('placar')}): {consenso.get('motivo')}")
    resposta = interrupt({"tipo": "escalonamento", "agente": "qualidade", "motivo": motivo, "votos": consenso.get("votos"),
                          "bloqueantes": bloqueantes[:10], "opcoes": ["aceitar", "mais_uma_iteracao", "encerrar"]})
    escolha = (resposta.get("escolha") if isinstance(resposta, dict) else str(resposta)).strip().lower()
    registro = {"demanda_id": estado.get("demanda_id"), "escolha": escolha, "iteracao": s["iteracao"], "bloqueantes": len(bloqueantes)}
    conversa = [AIMessage(content=f"[Tech Lead] Escalonamento: {motivo}"), HumanMessage(content=escolha)]
    if escolha == "mais_uma_iteracao":
        if s["decisao_consenso"] == "indeciso":  # indeciso não tem crítica objetiva: a rodada extra é uma nova avaliação de qualidade
            return Command(goto="roteador", update={"escalonamentos": [registro], "limite_iteracoes": s["iteracao"] + 1, "messages": conversa,
                                                    "quadro": [escrita("tech_lead", "consenso", {**consenso, "decisao": "ajustar", "motivo": "nova rodada pedida pela pessoa"})]})
        return Command(goto="roteador", update={"escalonamentos": [registro], "limite_iteracoes": s["iteracao"] + 1, "messages": conversa})
    decisao = escrita(HUMANO, "aprovacoes", {"tipo": "escalonamento", "escolha": escolha, "iteracao": s["iteracao"]})
    destino = "roteador" if escolha == "aceitar" else "consolidar"  # aceitar segue para documentação, auditoria e autorização
    return Command(goto=destino, update={"escalonamentos": [registro], "quadro": [decisao], "messages": conversa})


def no_escalar_falha(estado: EstadoSupervisor) -> Command:
    """F7.3: o especialista falhou mesmo com as novas tentativas do watchdog. A pessoa recebe o pacote de contexto
    (agente, erro, tentativas) e decide: tentar de novo (novas tentativas, em threads novas) ou encerrar a demanda."""
    falha = estado.get("falha") or {}
    agente = falha.get("agente")
    resposta = interrupt({"tipo": "falha_de_agente", "agente": agente, "erro": falha.get("erro"),
                          "tentativas": [{k: t.get(k) for k in ("tentativa", "classe", "prazo_s", "duracao_s", "contingencia", "mutacao")}
                                         for t in falha.get("tentativas") or []],
                          "opcoes": ["tentar_de_novo", "encerrar"]})
    escolha = (resposta.get("escolha") if isinstance(resposta, dict) else str(resposta or "")).strip().lower()
    escolha = escolha if escolha in ("tentar_de_novo", "encerrar") else "encerrar"
    registro = {"demanda_id": estado.get("demanda_id"), "tipo": "falha_de_agente", "agente": agente, "escolha": escolha,
                "tentativas": len(falha.get("tentativas") or [])}
    conversa = [AIMessage(content=f"[Tech Lead] {agente} falhou depois das novas tentativas do watchdog."), HumanMessage(content=escolha)]
    if escolha == "tentar_de_novo" and (agente in ESPECIALISTAS or agente in COORDENADORES):
        return Command(goto=f"delegar_{agente}", update={"escalonamentos": [registro], "falha": None, "messages": conversa})
    return Command(goto="consolidar", update={"escalonamentos": [registro], "falha": None, "messages": conversa,
                                              "quadro": [escrita(HUMANO, "aprovacoes", {"tipo": "falha_de_agente", "agente": agente, "escolha": escolha})]})


def no_decidir_orcamento(estado: EstadoSupervisor) -> Command:
    """Guardrail de custo (F5.8): com o orçamento estourado, a demanda para e a pessoa decide ampliar ou encerrar."""
    s = situacao(estado)
    limites = estado.get("orcamento") or orcamento.limites_padrao()
    resposta = interrupt({"tipo": "orcamento", "motivo": s["orcamento_estourado"], "gasto": s["gasto"], "limites": limites,
                          "por_agente": _gasto_por_agente(_quadro(estado)), "opcoes": ["ampliar", "encerrar"]})
    decisao = _decisao(resposta, "encerrar")
    decisao = decisao if decisao in ("ampliar", "encerrar") else "encerrar"
    registro = {"tipo": "orcamento", "decisao": decisao, "responsavel": _responsavel(resposta), "motivo": s["orcamento_estourado"],
                "gasto": s["gasto"], "limites_anteriores": limites}
    conversa = [AIMessage(content=f"[Tech Lead] Orçamento da demanda estourado ({s['orcamento_estourado']})."), HumanMessage(content=f"Orçamento: {decisao}")]
    atualizacao: dict = {"quadro": [escrita(HUMANO, "aprovacoes", registro)], "messages": conversa}
    if decisao == "ampliar":
        atualizacao["orcamento"] = orcamento.ampliado(s["gasto"], limites)
        return Command(goto="roteador", update=atualizacao)
    return Command(goto="consolidar", update=atualizacao)


def _gasto_por_agente(q: QuadroFabrica) -> dict:
    por_agente: dict = {}
    for c in q.custos:
        atual = por_agente.setdefault(c.get("agente"), {"tokens": 0, "tempo_s": 0.0, "chamadas": 0})
        atual["tokens"] += int(c.get("tokens") or 0)
        atual["tempo_s"] = round(atual["tempo_s"] + float(c.get("duracao_s") or 0), 2)
        atual["chamadas"] += 1
    return por_agente


def _no_perguntar_usuario(obter_transporte):
    def perguntar(estado: EstadoSupervisor) -> Command:
        pendente = estado["pendente"]
        resposta = interrupt({"tipo": "pergunta_de_especialista", "agente": pendente["agente"], "pergunta": pendente["pergunta"]})
        cartao = modulo_do_agente(pendente["agente"]).CARTAO
        if str(resposta).strip().lower() in ("__cancelar__", "cancelar"):
            aviso = AIMessage(content=f"Demanda cancelada pela pessoa enquanto o agente {cartao.titulo} aguardava uma resposta.")
            return Command(goto="consolidar", update={"pendente": None, "messages": [aviso]})
        escritor = get_stream_writer()
        retomada = obter_transporte().retomar(pendente["agente"], resposta, context_id=pendente["context_id"], task_id=pendente.get("task_id"),
                                              ao_evento=lambda ev: escritor({"agente": pendente["agente"], **ev}))
        comando = _aplicar_resposta(retomada, cartao)
        conversa = [AIMessage(content=f"[{cartao.titulo}] {pendente['pergunta']}"), HumanMessage(content=str(resposta))]
        return Command(goto=comando.goto, update={**comando.update, "messages": [*comando.update.get("messages", []), *conversa]})

    return perguntar


def no_fora_do_escopo(estado: EstadoSupervisor) -> dict:
    """O Agent Router não achou quem atenda o par (ação, recurso): a mensagem é recusada sem executar nada."""
    entrada = estado.get("entrada") or {}
    capacidades = sorted({c for sk in CARTAO.skills for c in sk.atende})
    texto = (f"Não sei atender esse pedido ({entrada.get('acao')}, {entrada.get('recurso')}). A fábrica implementa ou corrige "
             f"funcionalidades e responde sobre backlog, sprint, normas e dependências. Capacidades: {', '.join(capacidades)}.")
    return {"messages": [AIMessage(content=texto)]}


def consolidar(estado: EstadoSupervisor) -> dict:
    q = _quadro(estado)
    linhas = [f"**Demanda** ({estado.get('demanda_id', '')}): {(q.demanda or {}).get('texto', '')}"]
    if q.triagem:
        relacionados = ", ".join(q.triagem.get("chamados_relacionados") or []) or "nenhum"
        linhas.append(f"**Triagem (Tech Lead):** {'duplicada' if q.triagem.get('duplicada') else 'nova'}. Relacionados: {relacionados}.")
    if q.especificacao:
        plano = q.especificacao.get("plano") or {}
        historias = plano.get("historias") or []
        linhas.append(f"**Especificação (Requisitos):** épico \"{plano.get('epico', '')}\", {len(historias)} histórias, "
                      f"{sum(h.get('pontos', 0) for h in historias)} pontos.")
        if historias:
            linhas.append("\n".join(f"- {h['titulo']} ({h.get('pontos', '?')} pts)" for h in historias))
    if q.arquitetura:
        linhas.append(f"**Arquitetura (Arquiteto):** {q.arquitetura.get('titulo', '')}. {q.arquitetura.get('decisao', '')}")
    if q.estimativa:
        linhas.append(f"**Estimativa (Estimador):** {q.estimativa.get('total_pontos', '?')} pontos; saldo "
                      f"{q.estimativa.get('saldo_disponivel', '?')}. {q.estimativa.get('recomendacao', '')}")
    if q.codigo:
        linhas.append(f"**Código (Gerador):** branch `{q.codigo.get('branch')}`, commit `{q.codigo.get('commit')}`, "
                      f"{len(q.codigo.get('arquivos_alterados') or [])} arquivos: {', '.join(q.codigo.get('arquivos_alterados') or [])}.")
    revisoes = _da_demanda(estado, "revisoes")
    if revisoes:
        ultima = revisoes[-1]
        situacao_final = "aprovado" if ultima.get("aprovado") else "não aprovado"
        testes = ultima.get("testes") or {}
        linhas.append(f"**Qualidade (Revisor, QA e Segurança em paralelo):** {len(revisoes)} rodada(s), {situacao_final} na iteração "
                      f"{ultima.get('iteracao')} (consenso {ultima.get('decisao')}, placar {ultima.get('placar')}). Testes no sandbox: "
                      f"{testes.get('passaram', '?')} passaram, {testes.get('falharam', '?')} falharam. Decisões por rodada: "
                      f"{[r.get('decisao') for r in revisoes]}.")
    if q.documentacao:
        linhas.append(f"**Documentação:** PR \"{q.documentacao.get('titulo_pr', '')}\", commit `{q.documentacao.get('commit')}`, "
                      f"arquivos: {', '.join(q.documentacao.get('arquivos_atualizados') or []) or 'nenhum'}.")
    for e in _da_demanda(estado, "escalonamentos"):
        if e.get("tipo") == "falha_de_agente":
            linhas.append(f"**Falha de agente:** {e.get('agente')} falhou em {e.get('tentativas')} tentativa(s) do watchdog; a pessoa escolheu \"{e.get('escolha')}\".")
        else:
            linhas.append(f"**Escalonamento:** depois de {e.get('iteracao')} iterações, a pessoa escolheu \"{e.get('escolha')}\".")
    plano = _ultima_aprovacao(q, "plano")
    if plano:
        linhas.append(f"**Aprovação do plano (H1):** {plano.get('decisao')} por {plano.get('responsavel')}"
                      + (f". Observações: {plano['observacoes']}" if plano.get("observacoes") else "."))
    if q.auditoria:
        linhas.append(f"**Auditoria de fidelidade:** {'fiel' if q.auditoria.get('fiel') else 'NÃO fiel'}; "
                      f"{q.auditoria.get('cumpridas')}/{q.auditoria.get('total')} instruções cumpridas, "
                      f"{q.auditoria.get('criticas_descumpridas')} crítica(s) descumprida(s), {q.auditoria.get('sem_evidencia')} sem evidência.")
    autorizacao = _ultima_aprovacao(q, "autorizacao_entrega")
    if autorizacao:
        linhas.append(f"**Autorização da entrega (H2):** {autorizacao.get('decisao')} por {autorizacao.get('responsavel')}.")
    if q.entrega:
        pr, backlog = q.entrega.get("pr") or {}, q.entrega.get("backlog") or {}
        linhas.append(f"**Entrega:** PR {pr.get('url', pr.get('motivo', '-'))} ({pr.get('modo')}); "
                      f"{len(backlog.get('historias_criadas') or [])} história(s) no backlog"
                      + (f" (sprint {backlog['sprint']})" if backlog.get("sprint") else " (backlog)") + "; "
                      f"{len(backlog.get('issues') or [])} issue(s).")
    saida = saida_estruturada(estado)
    custo = saida["custo"]
    linhas.append(f"**Custo da demanda:** {custo['tokens']} tokens{' (estimados)' if custo['tokens_estimados'] else ''}, "
                  f"{custo['tempo_s']} s; orçamento {custo['limites']['tokens']} tokens e {custo['limites']['tempo_s']} s.")
    if saida["status"] != "entregue":
        linhas.append(f"Situação: {saida['status']}.")
    memorizado = memorizar_demanda(estado, saida)
    if memorizado:
        linhas.append(f"**Memória de longo prazo:** {', '.join(memorizado)}.")
    return {"messages": [AIMessage(content="\n\n".join(linhas))], "saida": saida}


def licoes_da_rodada(revisor: dict, qa: dict, seguranca: dict, limite: int = 6) -> list[str]:
    """Os achados que reprovaram a rodada, em frases curtas (vão para ("fabrica", "padroes_time"))."""
    licoes = [f"Revisor ({a.get('regra') or a.get('severidade')}): {a.get('descricao')}" for a in revisor.get("achados") or []
              if a.get("severidade") in ("bloqueante", "critica", "alta", "importante")]
    licoes += [f"QA: teste {f.get('teste')} falhou ({f.get('provavel_causa') or 'falha'})" for f in (qa.get("falhas_suite") or []) + (qa.get("falhas") or [])]
    licoes += [f"Segurança ({a.get('severidade')}): {a.get('descricao')}" for a in seguranca.get("achados") or []
               if a.get("severidade") in ("critica", "alta")]
    return [x[:300] for x in licoes[:limite]]


def memorizar_demanda(estado: EstadoSupervisor, saida: dict) -> list[str]:
    """F5.3: grava no Store o histórico da demanda, a ADR (se entregue) e as lições do portão de qualidade."""
    projeto, demanda_id = saida.get("projeto"), saida.get("demanda_id")
    if not projeto or not demanda_id:
        return []
    q = _quadro(estado)
    gravado = []
    try:
        store.lembrar(store.NS_HISTORICO, {"projeto": projeto, "demanda_id": demanda_id, "texto": (q.demanda or {}).get("texto"),
                                           "status": saida["status"], "historias": saida["historias"], "adr": saida["adr"],
                                           "pr": (saida["entrega"].get("pr") or {}).get("url"), "rodadas_qualidade": saida["qualidade"]["rodadas"]},
                      chave=demanda_id)
        gravado.append("histórico da demanda")
        if saida["status"] == "entregue" and q.arquitetura:
            store.lembrar(store.NS_ADRS, {"projeto": projeto, "demanda_id": demanda_id, "status": "aceita",
                                          **{k: q.arquitetura.get(k) for k in ("titulo", "contexto", "decisao", "consequencias")}}, chave=demanda_id)
            gravado.append("ADR aceita")
        licoes = [x for r in _da_demanda(estado, "revisoes") for x in r.get("licoes") or []]
        if licoes:
            store.lembrar(store.NS_PADROES, {"projeto": projeto, "demanda_id": demanda_id, "licoes": licoes}, chave=demanda_id)
            gravado.append(f"{len(licoes)} lição(ões) do portão de qualidade")
    except Exception as erro:  # a memória não pode derrubar a entrega
        log.warning("não gravou a memória de longo prazo da demanda %s: %s", demanda_id, erro)
    return gravado


def _recordar_demandas(projeto: Optional[str]) -> list[dict]:
    try:
        return store.recordar(store.NS_HISTORICO, projeto)
    except Exception as erro:
        log.warning("histórico de demandas indisponível: %s", erro)
        return []


class EntregaFabrica(BaseModel):
    """Saída estruturada final de uma demanda (para quem consome a API, não só o texto)."""

    demanda_id: Optional[str]
    status: Literal["entregue", "plano_rejeitado", "entrega_rejeitada", "orcamento_esgotado", "encerrada", "duplicada", "falhou"]
    projeto: Optional[str] = None
    historias: list[dict] = Field(default_factory=list)
    adr: Optional[str] = None
    estimativa: dict = Field(default_factory=dict)
    codigo: dict = Field(default_factory=dict)
    qualidade: dict = Field(default_factory=dict)
    auditoria: dict = Field(default_factory=dict)
    aprovacoes: list[dict] = Field(default_factory=list)
    entrega: dict = Field(default_factory=dict)
    tempo_por_agente_s: dict = Field(default_factory=dict)
    custo: dict = Field(default_factory=dict)  # tokens e tempo da demanda, com o orçamento em vigor
    falhas: list[dict] = Field(default_factory=list)  # agente e erro de cada resposta "failed"


def saida_estruturada(estado: EstadoSupervisor) -> dict:
    q = _quadro(estado)
    s = situacao(estado)
    if q.entrega:
        status = "entregue"
    elif s["plano"] == "rejeitar":
        status = "plano_rejeitado"
    elif s["entrega_autorizada"] == "rejeitar":
        status = "entrega_rejeitada"
    elif (_ultima_aprovacao(q, "orcamento") or {}).get("decisao") == "encerrar":
        status = "orcamento_esgotado"
    elif (q.triagem or {}).get("duplicada"):
        status = "duplicada"
    elif any(c.get("estado") == "failed" for c in q.custos):
        status = "falhou"
    else:
        status = "encerrada"
    revisoes = _da_demanda(estado, "revisoes")
    tempos: dict = {}
    for c in q.custos:
        tempos[c.get("agente")] = round(tempos.get(c.get("agente"), 0) + float(c.get("duracao_s") or 0), 2)
    return EntregaFabrica(
        demanda_id=estado.get("demanda_id"), status=status, projeto=(q.especificacao or {}).get("projeto") or (q.demanda or {}).get("projeto"),
        historias=[{"titulo": h.get("titulo"), "pontos": h.get("pontos")} for h in ((q.especificacao or {}).get("plano") or {}).get("historias") or []],
        adr=(q.arquitetura or {}).get("titulo"),
        estimativa={k: (q.estimativa or {}).get(k) for k in ("total_pontos", "saldo_disponivel", "cabe_na_sprint", "sprint_alvo")},
        codigo={k: (q.codigo or {}).get(k) for k in ("branch", "commit", "arquivos_alterados")},
        qualidade={"rodadas": len(revisoes), "decisoes": [r.get("decisao") for r in revisoes],
                   "testes": (revisoes[-1].get("testes") if revisoes else None)},
        auditoria={k: (q.auditoria or {}).get(k) for k in ("fiel", "cumpridas", "total", "criticas_descumpridas", "sem_evidencia")},
        aprovacoes=q.aprovacoes, entrega=q.entrega or {}, tempo_por_agente_s=tempos,
        custo={**s["gasto"], "limites": estado.get("orcamento") or orcamento.limites_padrao(), "por_agente": _gasto_por_agente(q)},
        falhas=[{"agente": c.get("agente"), "erro": c.get("erro")} for c in q.custos if c.get("estado") == "failed"],
    ).model_dump(mode="json")


def evento_do_supervisor(no: str, atualizacao: Any) -> Optional[dict]:
    """Resumo legível de cada passo do supervisor, para o streaming na interface."""
    if no == "despachar_qualidade":
        return {"no": no, "titulo": "Tech Lead", "detalhe": "fan-out: Revisor, QA e Segurança em paralelo"}
    if not isinstance(atualizacao, dict):
        return None
    escritas = atualizacao.get("quadro") if isinstance(atualizacao.get("quadro"), list) else []
    por_secao = {e.get("secao"): e.get("valor") for e in escritas if isinstance(e, dict) and "secao" in e}
    if no == "classificar":
        texto = "Demanda nova aberta" if "demanda" in por_secao else f"Consulta ({atualizacao.get('intencao', '')})"
        return {"no": no, "titulo": "Tech Lead", "detalhe": texto}
    if no == "triagem":
        tri = por_secao.get("triagem") or {}
        return {"no": no, "titulo": "Triagem", "detalhe": f"{'duplicada' if tri.get('duplicada') else 'nova'}; "
                f"{len(tri.get('chamados_relacionados') or [])} chamado(s) relacionado(s)"}
    if no == "roteador" and atualizacao.get("rotas"):
        r = atualizacao["rotas"][-1]
        alvo = r.get("decisao")
        detalhe = f"→ {alvo}" + (f" ({r['skill']})" if r.get("skill") else "") + (" [corrigida pelo guardrail]" if r.get("corrigida") else "")
        return {"no": no, "titulo": "Agent Router", "detalhe": detalhe, "justificativa": r.get("justificativa")}
    if no.startswith("delegar_"):
        agente = no.removeprefix("delegar_")
        custo = (por_secao.get("custos") or {})
        detalhe = f"{custo.get('estado', '?')} em {custo.get('duracao_s', '?')} s ({custo.get('transporte', '')})"
        parecer = por_secao.get(f"pareceres.{agente}") or {}
        if parecer:
            detalhe += f"; {'aprova' if parecer.get('aprovado') else 'reprova'} (confiança {parecer.get('confianca')})"
        if atualizacao.get("pendente"):
            detalhe += f"; pergunta: {atualizacao['pendente'].get('pergunta')}"
        return {"no": no, "titulo": modulo_do_agente(agente).CARTAO.titulo, "detalhe": detalhe}
    if no == "consenso":
        c = por_secao.get("consenso") or {}
        return {"no": no, "titulo": "Consenso", "detalhe": f"{c.get('decisao')} (placar {c.get('placar')})", "justificativa": c.get("motivo")}
    if no in ("perguntar_usuario", "escalar_humano", "escalar_falha", "aprovar_plano", "autorizar_entrega"):
        return {"no": no, "titulo": "Pessoa", "detalhe": "resposta recebida, fluxo retomado"}
    if no == "consolidar":
        return {"no": no, "titulo": "Tech Lead", "detalhe": "resposta composta"}
    if no == "atender_consulta":
        return {"no": no, "titulo": "Tech Lead", "detalhe": "consulta respondida"}
    return None


# ------------------------------------------------------------------------------------- grafo
def construir_supervisor(transporte: Any = None, hierarquico: Optional[bool] = None) -> StateGraph:
    """Versão 1 (padrão): o Tech Lead coordena os 10 especialistas. Versão 2 (`hierarquico=True` ou
    FABRICA_ARQUITETURA=hierarquica, F7.5): coordena 5 subordinados por AgentTool, dois deles líderes de célula."""
    if hierarquico is None:
        hierarquico = os.getenv("FABRICA_ARQUITETURA", "v1").strip().lower() in ("hierarquica", "v2")
    cache: dict[str, Any] = {"t": transporte}

    def obter_transporte():
        if not cache.get("pronto"):
            base = cache["t"] if cache["t"] is not None else criar_transporte()
            # F7.3: toda chamada a especialista passa pelo watchdog (FABRICA_WATCHDOG=0 desliga, para comparação)
            cache["t"] = base if os.getenv("FABRICA_WATCHDOG", "1") == "0" or isinstance(base, Watchdog) else Watchdog(base)
            cache["pronto"] = True
        return cache["t"]

    if hierarquico:
        return _grafo_hierarquico(obter_transporte)
    g = StateGraph(EstadoSupervisor)
    g.add_node("classificar", no_classificar, destinations=("atender_consulta", "triagem", "fora_do_escopo"))
    g.add_node("fora_do_escopo", no_fora_do_escopo)
    g.add_node("atender_consulta", construir_grafo(primeira_chamada_fixa=True).compile())  # subgrafo com chaves compartilhadas
    g.add_node("triagem", no_triagem, destinations=("roteador", "consolidar"))
    g.add_node("roteador", no_roteador, destinations=tuple(f"delegar_{a}" for a in [*PLANEJAMENTO, "gerador", "documentacao", "avaliador_auditor", "entrega"])
               + ("despachar_qualidade", "consolidar", "escalar_humano", "decidir_orcamento", *PASSOS_HUMANOS.values()))
    g.add_node("aprovar_plano", no_aprovar_plano, destinations=("roteador", "consolidar"))
    g.add_node("autorizar_entrega", no_autorizar_entrega, destinations=("roteador", "consolidar"))
    g.add_node("despachar_qualidade", no_despachar_qualidade, destinations=tuple(f"delegar_{a}" for a in QUALIDADE))
    g.add_node("consenso", no_consenso, destinations=("roteador",))
    g.add_node("escalar_humano", no_escalar_humano, destinations=("roteador", "consolidar"))
    g.add_node("decidir_orcamento", no_decidir_orcamento, destinations=("roteador", "consolidar"))
    g.add_node("escalar_falha", no_escalar_falha, destinations=("consolidar", *(f"delegar_{a}" for a in ESPECIALISTAS)))
    for agente in ESPECIALISTAS:
        g.add_node(f"delegar_{agente}", _no_delegar(agente, obter_transporte),
                   destinations=("roteador", "perguntar_usuario", "consolidar", "consenso", "escalar_falha"))
    g.add_node("perguntar_usuario", _no_perguntar_usuario(obter_transporte), destinations=("roteador", "perguntar_usuario", "consolidar", "escalar_falha"))
    g.add_node("consolidar", consolidar)
    g.add_edge(START, "classificar")
    g.add_edge("atender_consulta", END)
    g.add_edge("fora_do_escopo", END)
    g.add_edge("consolidar", END)
    return g


def _grafo_hierarquico(obter_transporte) -> StateGraph:
    """Versão 2 (F7.5): o mesmo Tech Lead na entrada (Agent Router, triagem, H1, H2, orçamento, consolidação), com o
    controlador do quadro sobre 5 subordinados. Sem fan-out, consenso nem escalonamento de qualidade no topo."""
    g = StateGraph(EstadoSupervisor)
    g.add_node("classificar", no_classificar, destinations=("atender_consulta", "triagem", "fora_do_escopo"))
    g.add_node("fora_do_escopo", no_fora_do_escopo)
    g.add_node("atender_consulta", construir_grafo(primeira_chamada_fixa=True).compile())
    g.add_node("triagem", no_triagem, destinations=("roteador", "consolidar"))
    g.add_node("roteador", no_roteador_hierarquico, destinations=tuple(f"delegar_{a}" for a in SUBORDINADOS)
               + ("consolidar", "decidir_orcamento", *PASSOS_HUMANOS.values()))
    g.add_node("aprovar_plano", no_aprovar_plano, destinations=("roteador", "consolidar"))
    g.add_node("autorizar_entrega", no_autorizar_entrega, destinations=("roteador", "consolidar"))
    g.add_node("decidir_orcamento", no_decidir_orcamento, destinations=("roteador", "consolidar"))
    g.add_node("escalar_falha", no_escalar_falha, destinations=("consolidar", *(f"delegar_{a}" for a in SUBORDINADOS)))
    for agente in SUBORDINADOS:
        g.add_node(f"delegar_{agente}", _no_delegar_por_agent_tool(agente, obter_transporte),
                   destinations=("roteador", "perguntar_usuario", "consolidar", "escalar_falha"))
    g.add_node("perguntar_usuario", _no_perguntar_usuario_hierarquico(obter_transporte),
               destinations=("roteador", "perguntar_usuario", "consolidar", "escalar_falha"))
    g.add_node("consolidar", consolidar)
    g.add_edge(START, "classificar")
    g.add_edge("atender_consulta", END)
    g.add_edge("fora_do_escopo", END)
    g.add_edge("consolidar", END)
    return g


grafo = para_servidor(construir_supervisor().compile(), "tech_lead")  # tags do agente nos traces do Agent Server (F6.3)
grafo_hierarquico = para_servidor(construir_supervisor(hierarquico=True).compile(), "tech_lead")  # versão 2 (F7.5)


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("TermosBusca")
def _termos_demo(texto: str) -> dict:
    demanda = texto.split("DEMANDA:", 1)[-1].strip().split("\n")[0]
    return {"termos": repositorio.slug(demanda, palavras=2).split("-")[:2]}


@roteiro.registrar_estruturador("Triagem")
def _triagem_demo(texto: str) -> dict:
    return {"duplicada": False, "chamados_relacionados": [], "justificativa": "[modo demonstração] Nenhum chamado cobre a mesma demanda."}

