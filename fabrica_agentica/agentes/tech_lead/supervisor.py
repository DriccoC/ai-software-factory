"""Tech Lead como supervisor da fábrica (fase 2): delega aos especialistas e compõe o resultado.

    START -> classificar --consulta--> atender_consulta (o Tech Lead ReAct da fase 1, subgrafo) -> END
                 |
                 +--demanda--> triagem --duplicada--> consolidar -> END
                                  |
                                  +--> roteador (Agent Router) --> delegar_<especialista> --> roteador ...
                                            |                            |
                                            |                            +--input-required--> perguntar_usuario --> roteador
                                            +--concluir--> consolidar -> END

- `classificar`: intenção da mensagem (mesmo reconhecedor da etapa 1). Pedido de planejamento ou implementação
  abre uma demanda nova e um quadro novo; o resto é consulta e vai ao Tech Lead ReAct da fase 1.
- `triagem`: busca chamados parecidos (issues e backlog) e decide se a demanda é duplicada.
- `roteador`: Agent Router. Um LLM escolhe o próximo especialista pelas skills dos Agent Cards e pelo estado do
  quadro. Guardrail: se a escolha não for executável (insumo faltando, agente já usado nesta versão), ela é
  trocada pela ordem padrão e o registro da rota marca `corrigida=True`.
- `delegar_<especialista>`: monta a tarefa (só a fatia do quadro que o contrato do agente permite ler), envia pelo
  transporte (subgrafo local ou A2A) e grava o artefato na seção do agente no quadro.
- `perguntar_usuario`: quando um especialista pede um dado (input-required), o supervisor pausa com interrupt(),
  repassa a pergunta à pessoa e retoma o especialista com a resposta.
- `consolidar`: compõe a resposta final a partir do quadro (sem LLM: só o que os agentes produziram).
"""

from __future__ import annotations

import json
import operator
import re
import uuid
from typing import Annotated, Any, Literal, Optional, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field
from typing_extensions import NotRequired

from fabrica_agentica.a2a.transporte import ESPECIALISTAS, criar_transporte, modulo_do_agente
from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import RespostaAgente, TarefaA2A
from fabrica_agentica.agentes.tech_lead.grafo import construir_grafo
from fabrica_agentica.config import criar_llm, texto_de
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas import repositorio
from fabrica_agentica.ferramentas.catalogo import buscar_issues_github, consultar_backlog_sql
from fabrica_agentica.grafo.estado import NOVO_QUADRO, QuadroFabrica, escrever_no_quadro, escrita, fatia_para, ler_quadro
from fabrica_agentica.memoria import intencao as fluxo

CARTAO = CartaoAgente(
    nome="tech_lead",
    titulo="Tech Lead (supervisor)",
    descricao="Supervisor da AI Software Factory: faz a triagem da demanda, delega aos especialistas por A2A e compõe o resultado. Também responde consultas sobre backlog, normas e dependências.",
    skills=[
        Skill(id="atender_demanda", nome="Atender demanda", descricao="Da triagem à especificação, arquitetura, estimativa e código, coordenando os especialistas"),
        Skill(id="atender_consulta", nome="Atender consulta", descricao="Capacidade de sprint, normas do manual, dependências e backlog (ReAct da fase 1)"),
    ],
    secao_quadro="demanda",
)

INTENCOES_DE_DEMANDA = {"planejar_demanda"}
PRE_REQUISITOS = {"requisitos": [], "arquiteto": ["especificacao"], "estimador": ["especificacao"], "gerador": ["especificacao", "arquitetura"]}
ORDEM_PADRAO = ["requisitos", "arquiteto", "estimador", "gerador"]
LIMITE_DELEGACOES = 8


class EstadoSupervisor(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    quadro: NotRequired[Annotated[dict, escrever_no_quadro]]
    demanda_id: NotRequired[str]
    intencao: NotRequired[str]
    entidades: NotRequired[dict]
    rotas: NotRequired[Annotated[list[dict], operator.add]]
    pendente: NotRequired[Optional[dict]]


class TermosBusca(BaseModel):
    termos: list[str] = Field(description="1 a 3 termos curtos (uma ou duas palavras) para achar chamados parecidos, ex.: 'estorno'")


class Triagem(BaseModel):
    duplicada: bool = Field(description="true só se já existe chamado aberto que cobre a mesma demanda")
    chamados_relacionados: list[str] = Field(description="Issues ou histórias relacionadas, com número e título")
    justificativa: str


class DecisaoRoteamento(BaseModel):
    proximo: Literal["requisitos", "arquiteto", "estimador", "gerador", "concluir"]
    skill: str = Field(description="id da skill do Agent Card que será acionada (vazio se concluir)")
    justificativa: str


def _quadro(estado: EstadoSupervisor) -> QuadroFabrica:
    return ler_quadro(estado.get("quadro"))


def _ultima_pergunta(estado: EstadoSupervisor) -> str:
    return next((texto_de(m) for m in reversed(estado["messages"]) if isinstance(m, HumanMessage)), "")


def _cartoes() -> dict:
    return {nome: modulo_do_agente(nome).CARTAO for nome in ESPECIALISTAS}


def _preenchidas(quadro: QuadroFabrica) -> list[str]:
    return [s for s in ("especificacao", "arquitetura", "estimativa", "codigo") if getattr(quadro, s)]


def _visitados(estado: EstadoSupervisor) -> list[str]:
    return [r["agente"] for r in estado.get("rotas") or [] if r.get("agente") and r.get("demanda_id") == estado.get("demanda_id")]


def proximo_padrao(quadro: QuadroFabrica, visitados: list[str]) -> str:
    """Ordem padrão (fallback do Agent Router): o primeiro agente ainda não usado cujo insumo existe."""
    tem_repo = bool((quadro.demanda or {}).get("tem_repositorio"))
    for agente in ORDEM_PADRAO:
        if agente in visitados or (agente == "gerador" and not tem_repo):
            continue
        if all(getattr(quadro, p) for p in PRE_REQUISITOS[agente]):
            return agente
    return "concluir"


def executavel(agente: str, quadro: QuadroFabrica, visitados: list[str]) -> bool:
    if agente == "concluir":
        return True
    if agente in visitados:
        return False
    if agente == "gerador" and not (quadro.demanda or {}).get("tem_repositorio"):
        return False
    return all(getattr(quadro, p) for p in PRE_REQUISITOS[agente])


# ------------------------------------------------------------------------------------- nós
def no_classificar(estado: EstadoSupervisor) -> Command:
    pergunta = _ultima_pergunta(estado)
    reconhecido = fluxo.reconhecer(pergunta, estado.get("entidades") or {})
    entidades = fluxo.atualizar_estado(estado.get("entidades") or {}, reconhecido)
    if reconhecido.intencao not in INTENCOES_DE_DEMANDA:
        return Command(goto="atender_consulta", update={"intencao": reconhecido.intencao, "entidades": entidades})
    projeto = reconhecido.projeto or roteiro.extrair_projeto(pergunta)
    demanda_id = uuid.uuid4().hex[:12]
    demanda = {"demanda_id": demanda_id, "texto": pergunta, "projeto": projeto,
               "tem_repositorio": bool(repositorio.pasta_do_projeto(projeto))}
    return Command(goto="triagem", update={
        "intencao": reconhecido.intencao, "entidades": entidades, "demanda_id": demanda_id, "pendente": None,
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
    for termo in termos:
        achados.append({"fonte": "github", "termo": termo, "resultado": buscar_issues_github.invoke({"termo": termo})[:1500]})
        seguro = re.sub(r"[^0-9a-záéíóúâêôãõç ]", "", termo.lower())[:40]
        if seguro:
            sql = ("SELECT h.historia_id, h.titulo, h.status FROM historias h JOIN projetos p USING (projeto_id) "
                   f"WHERE lower(h.titulo) LIKE '%{seguro}%' LIMIT 10")
            achados.append({"fonte": "backlog", "termo": termo, "resultado": consultar_backlog_sql.invoke({"consulta_sql": sql})[:1500]})
    triagem = criar_llm("auxiliar").with_structured_output(Triagem, method="json_schema").invoke(
        "Você faz a triagem de demandas do Tech Lead. Com os chamados encontrados, diga se a demanda já está coberta por "
        "um chamado aberto (duplicada) e liste os relacionados. Seja conservador: só é duplicada se o chamado cobrir a mesma "
        f"coisa.\n\nDEMANDA: {demanda.get('texto', '')}\n\nCHAMADOS ENCONTRADOS:\n{json.dumps(achados, ensure_ascii=False)}\n\n"
    )
    dados = triagem.model_dump() | {"termos": termos}
    return Command(goto="consolidar" if triagem.duplicada else "roteador", update={"quadro": [escrita("tech_lead", "triagem", dados)]})


def no_roteador(estado: EstadoSupervisor) -> Command:
    quadro = _quadro(estado)
    visitados = _visitados(estado)
    if len(visitados) >= LIMITE_DELEGACOES:
        return Command(goto="consolidar", update={"rotas": [{"demanda_id": estado.get("demanda_id"), "decisao": "concluir", "motivo": "limite de delegações"}]})
    cartoes = _cartoes()
    preenchidas = _preenchidas(quadro)
    decisao: DecisaoRoteamento = criar_llm("auxiliar").with_structured_output(DecisaoRoteamento, method="json_schema").invoke(
        "Você é o Agent Router do Tech Lead (supervisor da fábrica). Escolha o próximo agente especialista para avançar a "
        "demanda, ou 'concluir' quando o trabalho desta etapa estiver completo. Use as descrições e skills dos Agent Cards. "
        "Cada agente atua no máximo uma vez nesta versão, e só quando o insumo de que ele precisa já está no quadro.\n\n"
        f"AGENTES (Agent Cards):\n" + "\n".join(c.para_roteador() for c in cartoes.values()) + "\n\n"
        f"DEMANDA: {(quadro.demanda or {}).get('texto', '')}\n"
        f"TEM_REPOSITORIO: {'sim' if (quadro.demanda or {}).get('tem_repositorio') else 'não'}\n"
        f"PREENCHIDAS: {json.dumps(preenchidas)}\nJA_ATUARAM: {json.dumps(visitados)}\n\n"
    )
    escolhido, corrigida = decisao.proximo, False
    if not executavel(escolhido, quadro, visitados):
        escolhido, corrigida = proximo_padrao(quadro, visitados), True
    skill = decisao.skill if not corrigida and escolhido != "concluir" else (cartoes[escolhido].skills[0].id if escolhido in cartoes else "")
    rota = {"demanda_id": estado.get("demanda_id"), "agente": None if escolhido == "concluir" else escolhido, "decisao": escolhido,
            "skill": skill, "justificativa": decisao.justificativa, "sugerido": decisao.proximo, "corrigida": corrigida}
    destino = "consolidar" if escolhido == "concluir" else f"delegar_{escolhido}"
    return Command(goto=destino, update={"rotas": [rota]})


def _aplicar_resposta(resposta: RespostaAgente, cartao) -> Command:
    custo = escrita(resposta.agente, "custos", {"agente": resposta.agente, "duracao_s": resposta.duracao_s, "transporte": resposta.transporte, "estado": resposta.estado})
    if resposta.estado == "input-required":
        pendente = {"agente": resposta.agente, "pergunta": resposta.pergunta, "context_id": resposta.context_id, "task_id": resposta.task_id}
        return Command(goto="perguntar_usuario", update={"pendente": pendente, "quadro": [custo]})
    if resposta.estado == "failed":
        aviso = AIMessage(content=f"O agente {cartao.titulo} falhou: {resposta.erro}")
        return Command(goto="consolidar", update={"pendente": None, "quadro": [custo], "messages": [aviso]})
    artefato = escrita(resposta.agente, cartao.secao_quadro, resposta.artefato)
    return Command(goto="roteador", update={"pendente": None, "quadro": [artefato, custo]})


def _no_delegar(agente: str, obter_transporte):
    def delegar(estado: EstadoSupervisor) -> Command:
        quadro = _quadro(estado)
        cartao = modulo_do_agente(agente).CARTAO
        rota = (estado.get("rotas") or [{}])[-1]
        skill = rota.get("skill") or cartao.skills[0].id
        tarefa = TarefaA2A(demanda_id=estado["demanda_id"], skill=skill, entradas=fatia_para(quadro, agente))
        instrucao = f"Skill {skill}. Demanda: {(quadro.demanda or {}).get('texto', '')}"
        return _aplicar_resposta(obter_transporte().enviar(agente, instrucao, tarefa), cartao)

    return delegar


def _no_perguntar_usuario(obter_transporte):
    def perguntar(estado: EstadoSupervisor) -> Command:
        pendente = estado["pendente"]
        resposta = interrupt({"tipo": "pergunta_de_especialista", "agente": pendente["agente"], "pergunta": pendente["pergunta"]})
        cartao = modulo_do_agente(pendente["agente"]).CARTAO
        retomada = obter_transporte().retomar(pendente["agente"], resposta, context_id=pendente["context_id"], task_id=pendente.get("task_id"))
        comando = _aplicar_resposta(retomada, cartao)
        conversa = [AIMessage(content=f"[{cartao.titulo}] {pendente['pergunta']}"), HumanMessage(content=str(resposta))]
        return Command(goto=comando.goto, update={**comando.update, "messages": [*comando.update.get("messages", []), *conversa]})

    return perguntar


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
        linhas += [f"  - {h['titulo']} ({h.get('pontos', '?')} pts)" for h in historias]
    if q.arquitetura:
        linhas.append(f"**Arquitetura (Arquiteto):** {q.arquitetura.get('titulo', '')}. {q.arquitetura.get('decisao', '')}")
    if q.estimativa:
        linhas.append(f"**Estimativa (Estimador):** {q.estimativa.get('total_pontos', '?')} pontos; saldo "
                      f"{q.estimativa.get('saldo_disponivel', '?')}. {q.estimativa.get('recomendacao', '')}")
    if q.codigo:
        linhas.append(f"**Código (Gerador):** branch `{q.codigo.get('branch')}`, commit `{q.codigo.get('commit')}`, "
                      f"{len(q.codigo.get('arquivos_alterados') or [])} arquivos: {', '.join(q.codigo.get('arquivos_alterados') or [])}.")
    linhas.append("Próximos passos: revisão do código, testes e segurança, e aprovação humana antes do pull request.")
    return {"messages": [AIMessage(content="\n".join(linhas))]}


# ------------------------------------------------------------------------------------- grafo
def construir_supervisor(transporte: Any = None) -> StateGraph:
    cache: dict[str, Any] = {"t": transporte}

    def obter_transporte():
        if cache["t"] is None:
            cache["t"] = criar_transporte()
        return cache["t"]

    g = StateGraph(EstadoSupervisor)
    g.add_node("classificar", no_classificar, destinations=("atender_consulta", "triagem"))
    g.add_node("atender_consulta", construir_grafo(primeira_chamada_fixa=True).compile())  # subgrafo com chaves compartilhadas
    g.add_node("triagem", no_triagem, destinations=("roteador", "consolidar"))
    g.add_node("roteador", no_roteador, destinations=tuple(f"delegar_{a}" for a in ESPECIALISTAS) + ("consolidar",))
    for agente in ESPECIALISTAS:
        g.add_node(f"delegar_{agente}", _no_delegar(agente, obter_transporte), destinations=("roteador", "perguntar_usuario", "consolidar"))
    g.add_node("perguntar_usuario", _no_perguntar_usuario(obter_transporte), destinations=("roteador", "perguntar_usuario", "consolidar"))
    g.add_node("consolidar", consolidar)
    g.add_edge(START, "classificar")
    g.add_edge("atender_consulta", END)
    g.add_edge("consolidar", END)
    return g


grafo = construir_supervisor().compile()


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("TermosBusca")
def _termos_demo(texto: str) -> dict:
    demanda = texto.split("DEMANDA:", 1)[-1].strip().split("\n")[0]
    return {"termos": repositorio.slug(demanda, palavras=2).split("-")[:2]}


@roteiro.registrar_estruturador("Triagem")
def _triagem_demo(texto: str) -> dict:
    return {"duplicada": False, "chamados_relacionados": [], "justificativa": "[modo demonstração] Nenhum chamado cobre a mesma demanda."}


@roteiro.registrar_estruturador("DecisaoRoteamento")
def _roteamento_demo(texto: str) -> dict:
    preenchidas = json.loads(re.search(r"PREENCHIDAS: (\[.*?\])", texto).group(1))
    visitados = json.loads(re.search(r"JA_ATUARAM: (\[.*?\])", texto).group(1))
    quadro = QuadroFabrica(demanda={"tem_repositorio": "TEM_REPOSITORIO: sim" in texto}, **{s: {"ok": True} for s in preenchidas})
    proximo = proximo_padrao(quadro, visitados)
    skill = modulo_do_agente(proximo).CARTAO.skills[0].id if proximo != "concluir" else ""
    return {"proximo": proximo, "skill": skill, "justificativa": "[modo demonstração] ordem padrão"}
