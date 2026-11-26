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
from langgraph.config import get_stream_writer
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
from fabrica_agentica.grafo.estado import HUMANO, NOVO_QUADRO, QuadroFabrica, escrever_no_quadro, escrita, fatia_para, ler_quadro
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
PRE_REQUISITOS = {"requisitos": [], "arquiteto": ["especificacao"], "estimador": ["especificacao"],
                  "gerador": ["especificacao", "arquitetura"], "revisor": ["codigo"]}
PLANEJAMENTO = ["requisitos", "arquiteto", "estimador"]
LIMITE_ITERACOES = 3  # rodadas Gerador -> Revisor antes de escalar ao humano
LIMITE_DELEGACOES = 14


class EstadoSupervisor(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    quadro: NotRequired[Annotated[dict, escrever_no_quadro]]
    demanda_id: NotRequired[str]
    intencao: NotRequired[str]
    entidades: NotRequired[dict]
    rotas: NotRequired[Annotated[list[dict], operator.add]]
    pendente: NotRequired[Optional[dict]]
    revisoes: NotRequired[Annotated[list[dict], operator.add]]  # uma entrada por parecer do Revisor (laço de reflexão)
    escalonamentos: NotRequired[Annotated[list[dict], operator.add]]
    limite_iteracoes: NotRequired[int]


class TermosBusca(BaseModel):
    termos: list[str] = Field(description="1 a 3 termos curtos (uma ou duas palavras) para achar chamados parecidos, ex.: 'estorno'")


class Triagem(BaseModel):
    duplicada: bool = Field(description="true só se já existe chamado aberto que cobre a mesma demanda")
    chamados_relacionados: list[str] = Field(description="Issues ou histórias relacionadas, com número e título")
    justificativa: str


class DecisaoRoteamento(BaseModel):
    proximo: Literal["requisitos", "arquiteto", "estimador", "gerador", "revisor", "concluir"]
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


def _da_demanda(estado: EstadoSupervisor, chave: str) -> list[dict]:
    return [r for r in estado.get(chave) or [] if r.get("demanda_id") == estado.get("demanda_id")]


def situacao(estado: EstadoSupervisor) -> dict:
    """O que o roteador precisa saber, tirado do quadro e do registro de rotas da demanda atual."""
    q = _quadro(estado)
    visitados = [r["agente"] for r in _da_demanda(estado, "rotas") if r.get("agente")]
    secoes = [h.secao for h in q.historico]
    ultimo_codigo = max((i for i, s in enumerate(secoes) if s == "codigo"), default=-1)
    ultimo_parecer = max((i for i, s in enumerate(secoes) if s == "pareceres.revisor"), default=-1)
    revisado = ultimo_codigo >= 0 and ultimo_parecer > ultimo_codigo
    return {
        "preenchidas": _preenchidas(q),
        "ja_atuaram": visitados,
        "tem_repositorio": bool((q.demanda or {}).get("tem_repositorio")),
        "iteracao": visitados.count("gerador"),
        "limite_iteracoes": estado.get("limite_iteracoes") or LIMITE_ITERACOES,
        "codigo_revisado": revisado,
        "codigo_aprovado": bool((q.pareceres.get("revisor") or {}).get("aprovado")) if revisado else None,
        "aceito_com_ressalvas": any(e.get("escolha") == "aceitar" for e in _da_demanda(estado, "escalonamentos")),
    }


def executavel(agente: str, s: dict) -> bool:
    """Se o agente pode atuar agora. É também o guardrail do Agent Router."""
    tem = lambda secao: secao in s["preenchidas"]  # noqa: E731
    if agente == "concluir":
        # código novo não sai sem revisão aprovada (ou aceite humano depois do escalonamento)
        return not tem("codigo") or bool(s["codigo_revisado"] and s["codigo_aprovado"]) or s["aceito_com_ressalvas"]
    if agente in PLANEJAMENTO:
        return agente not in s["ja_atuaram"] and all(tem(p) for p in PRE_REQUISITOS[agente])
    if agente == "gerador":
        if not s["tem_repositorio"] or not all(tem(p) for p in PRE_REQUISITOS["gerador"]):
            return False
        if s["iteracao"] == 0:
            return True
        return bool(s["codigo_revisado"]) and s["codigo_aprovado"] is False and s["iteracao"] < s["limite_iteracoes"]
    if agente == "revisor":
        return tem("codigo") and not s["codigo_revisado"]
    return False


def precisa_escalar(s: dict) -> bool:
    return ("codigo" in s["preenchidas"] and bool(s["codigo_revisado"]) and s["codigo_aprovado"] is False
            and s["iteracao"] >= s["limite_iteracoes"] and not s["aceito_com_ressalvas"])


def proximo_padrao(s: dict) -> str:
    """Ordem padrão (fallback do Agent Router)."""
    for agente in [*PLANEJAMENTO, "gerador", "revisor"]:
        if executavel(agente, s):
            return agente
    return "concluir"


def skill_para(agente: str, s: dict, sugerida: str, cartoes: dict) -> str:
    if agente == "gerador":
        return "implementar_spec" if s["iteracao"] == 0 else "aplicar_ajustes"
    ids = [sk.id for sk in cartoes[agente].skills]
    return sugerida if sugerida in ids else ids[0]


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
    s = situacao(estado)
    demanda_id = estado.get("demanda_id")
    if precisa_escalar(s):
        rota = {"demanda_id": demanda_id, "agente": None, "decisao": "escalar", "skill": "", "sugerido": None, "corrigida": False,
                "justificativa": f"{s['iteracao']} iterações sem aprovação do Revisor (limite {s['limite_iteracoes']})"}
        return Command(goto="escalar_humano", update={"rotas": [rota]})
    if len(s["ja_atuaram"]) >= LIMITE_DELEGACOES:
        rota = {"demanda_id": demanda_id, "agente": None, "decisao": "concluir", "skill": "", "sugerido": None, "corrigida": True,
                "justificativa": "limite de delegações atingido"}
        return Command(goto="consolidar", update={"rotas": [rota]})
    cartoes = _cartoes()
    quadro = _quadro(estado)
    decisao: DecisaoRoteamento = criar_llm("auxiliar").with_structured_output(DecisaoRoteamento, method="json_schema").invoke(
        "Você é o Agent Router do Tech Lead (supervisor da fábrica). Escolha o próximo agente especialista para avançar a "
        "demanda, ou 'concluir', usando as descrições e skills dos Agent Cards e a situação atual.\n"
        "Regras do fluxo: (1) Requisitos, Arquiteto e Estimador atuam uma vez cada, quando o insumo deles existe; (2) o Gerador "
        "só atua se houver repositório; (3) todo código novo passa pelo Revisor antes de concluir; (4) se o Revisor reprovou, o "
        "Gerador aplica os ajustes (skill aplicar_ajustes) e o Revisor revisa de novo, até o limite de iterações; (5) só conclua "
        "quando o código estiver aprovado, ou quando não houver código.\n\n"
        "AGENTES (Agent Cards):\n" + "\n".join(c.para_roteador() for c in cartoes.values()) + "\n\n"
        f"DEMANDA: {(quadro.demanda or {}).get('texto', '')}\nSITUACAO: {json.dumps(s, ensure_ascii=False)}\n\n"
    )
    escolhido, corrigida = decisao.proximo, False
    if not executavel(escolhido, s):
        escolhido, corrigida = proximo_padrao(s), True
    skill = "" if escolhido == "concluir" else skill_para(escolhido, s, decisao.skill, cartoes)
    rota = {"demanda_id": demanda_id, "agente": None if escolhido == "concluir" else escolhido, "decisao": escolhido,
            "skill": skill, "justificativa": decisao.justificativa, "sugerido": decisao.proximo, "corrigida": corrigida,
            "iteracao": s["iteracao"]}
    destino = "consolidar" if escolhido == "concluir" else f"delegar_{escolhido}"
    return Command(goto=destino, update={"rotas": [rota]})


def _aplicar_resposta(resposta: RespostaAgente, cartao, extra: Optional[dict] = None) -> Command:
    custo = escrita(resposta.agente, "custos", {"agente": resposta.agente, "duracao_s": resposta.duracao_s, "transporte": resposta.transporte, "estado": resposta.estado})
    if resposta.estado == "input-required":
        pendente = {"agente": resposta.agente, "pergunta": resposta.pergunta, "context_id": resposta.context_id, "task_id": resposta.task_id}
        return Command(goto="perguntar_usuario", update={"pendente": pendente, "quadro": [custo]})
    if resposta.estado == "failed":
        aviso = AIMessage(content=f"O agente {cartao.titulo} falhou: {resposta.erro}")
        return Command(goto="consolidar", update={"pendente": None, "quadro": [custo], "messages": [aviso]})
    artefato = escrita(resposta.agente, cartao.secao_quadro, resposta.artefato)
    return Command(goto="roteador", update={"pendente": None, "quadro": [artefato, custo], **(extra or {})})


def _registro_de_revisao(estado: EstadoSupervisor, artefato: dict, iteracao: int) -> dict:
    return {"revisoes": [{"demanda_id": estado.get("demanda_id"), "iteracao": iteracao, "aprovado": artefato.get("aprovado"),
                          "bloqueantes": artefato.get("bloqueantes"), "lint_erros": (artefato.get("lint") or {}).get("erros"),
                          "aprovacao_corrigida_pelo_lint": artefato.get("aprovacao_corrigida_pelo_lint"),
                          "commit": (_quadro(estado).codigo or {}).get("commit")}]}


def achados_para_instrucao(parecer: dict, iteracao: int) -> str:
    achados = parecer.get("achados") or []
    linhas = [f"PARECER DO REVISOR (iteração {iteracao - 1}): {'aprovado' if parecer.get('aprovado') else 'reprovado'}. "
              f"{parecer.get('resumo', '')}", "ACHADOS A CORRIGIR (mais graves primeiro):"]
    ordem = {"bloqueante": 0, "importante": 1, "sugestao": 2}
    for a in sorted(achados, key=lambda a: ordem.get(a.get("severidade"), 3)):
        local = f"{a.get('arquivo')}" + (f":{a['linha']}" if a.get("linha") else "")
        linhas.append(f"- [{a.get('severidade')}] {local} ({a.get('regra')}): {a.get('descricao')} → {a.get('correcao_sugerida')}")
    if parecer.get("criterios_sem_teste"):
        linhas.append("CRITÉRIOS SEM TESTE: " + "; ".join(parecer["criterios_sem_teste"]))
    return "\n".join(linhas)


def _no_delegar(agente: str, obter_transporte):
    def delegar(estado: EstadoSupervisor) -> Command:
        quadro = _quadro(estado)
        cartao = modulo_do_agente(agente).CARTAO
        rota = (estado.get("rotas") or [{}])[-1]
        skill = rota.get("skill") or cartao.skills[0].id
        entradas = fatia_para(quadro, agente)
        iteracao = situacao(estado)["iteracao"]
        if agente in ("gerador", "revisor"):
            entradas["iteracao"] = iteracao  # o roteador já registrou o Gerador desta rodada
        tarefa = TarefaA2A(demanda_id=estado["demanda_id"], skill=skill, entradas=entradas)
        instrucao = f"Skill {skill}. Demanda: {(quadro.demanda or {}).get('texto', '')}"
        if skill == "aplicar_ajustes":
            # a crítica vai também no texto da instrução, não só aninhada no JSON da tarefa (entradas.pareceres.revisor)
            instrucao += "\n\n" + achados_para_instrucao(quadro.pareceres.get("revisor") or {}, iteracao)
        escritor = get_stream_writer()  # eventos internos do especialista sobem pelo stream "custom" do supervisor
        resposta = obter_transporte().enviar(agente, instrucao, tarefa, ao_evento=lambda ev: escritor({"agente": agente, **ev}))
        extra = _registro_de_revisao(estado, resposta.artefato or {}, iteracao) if agente == "revisor" and resposta.estado == "completed" else None
        return _aplicar_resposta(resposta, cartao, extra)

    return delegar


def no_escalar_humano(estado: EstadoSupervisor) -> Command:
    """Limite de iterações sem aprovação: a decisão sobe para a pessoa (fallback humano)."""
    s = situacao(estado)
    parecer = _quadro(estado).pareceres.get("revisor") or {}
    bloqueantes = [f"{a.get('arquivo')}: {a.get('descricao')}" for a in parecer.get("achados") or [] if a.get("severidade") == "bloqueante"][:10]
    resposta = interrupt({"tipo": "escalonamento", "agente": "revisor", "motivo": f"O código não foi aprovado em {s['iteracao']} iterações.",
                          "bloqueantes": bloqueantes, "opcoes": ["aceitar", "mais_uma_iteracao", "encerrar"]})
    escolha = (resposta.get("escolha") if isinstance(resposta, dict) else str(resposta)).strip().lower()
    registro = {"demanda_id": estado.get("demanda_id"), "escolha": escolha, "iteracao": s["iteracao"], "bloqueantes": len(bloqueantes)}
    conversa = [AIMessage(content=f"[Tech Lead] Escalonamento: o código não foi aprovado em {s['iteracao']} iterações."), HumanMessage(content=escolha)]
    if escolha == "mais_uma_iteracao":
        return Command(goto="roteador", update={"escalonamentos": [registro], "limite_iteracoes": s["iteracao"] + 1, "messages": conversa})
    decisao = escrita(HUMANO, "aprovacoes", {"tipo": "escalonamento", "escolha": escolha, "iteracao": s["iteracao"]})
    return Command(goto="consolidar", update={"escalonamentos": [registro], "quadro": [decisao], "messages": conversa})


def _no_perguntar_usuario(obter_transporte):
    def perguntar(estado: EstadoSupervisor) -> Command:
        pendente = estado["pendente"]
        resposta = interrupt({"tipo": "pergunta_de_especialista", "agente": pendente["agente"], "pergunta": pendente["pergunta"]})
        cartao = modulo_do_agente(pendente["agente"]).CARTAO
        escritor = get_stream_writer()
        retomada = obter_transporte().retomar(pendente["agente"], resposta, context_id=pendente["context_id"], task_id=pendente.get("task_id"),
                                              ao_evento=lambda ev: escritor({"agente": pendente["agente"], **ev}))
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
        linhas.append(f"**Revisão (Revisor):** {len(revisoes)} rodada(s), {situacao_final} na iteração {ultima.get('iteracao')}. "
                      f"Bloqueantes por rodada: {[r.get('bloqueantes') for r in revisoes]}.")
    for e in _da_demanda(estado, "escalonamentos"):
        linhas.append(f"**Escalonamento:** depois de {e.get('iteracao')} iterações, a pessoa escolheu \"{e.get('escolha')}\".")
    linhas.append("Próximos passos: testes e segurança, e aprovação humana antes do pull request.")
    return {"messages": [AIMessage(content="\n\n".join(linhas))]}


def evento_do_supervisor(no: str, atualizacao: Any) -> Optional[dict]:
    """Resumo legível de cada passo do supervisor, para o streaming na interface."""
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
        for rev in atualizacao.get("revisoes") or []:
            detalhe += f"; {'aprovado' if rev.get('aprovado') else 'reprovado'}, {rev.get('bloqueantes')} bloqueante(s), lint {rev.get('lint_erros')}"
        if atualizacao.get("pendente"):
            detalhe += f"; pergunta: {atualizacao['pendente'].get('pergunta')}"
        return {"no": no, "titulo": modulo_do_agente(agente).CARTAO.titulo, "detalhe": detalhe}
    if no in ("perguntar_usuario", "escalar_humano"):
        return {"no": no, "titulo": "Pessoa", "detalhe": "resposta recebida, fluxo retomado"}
    if no == "consolidar":
        return {"no": no, "titulo": "Tech Lead", "detalhe": "resposta composta"}
    if no == "atender_consulta":
        return {"no": no, "titulo": "Tech Lead", "detalhe": "consulta respondida"}
    return None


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
    g.add_node("roteador", no_roteador, destinations=tuple(f"delegar_{a}" for a in ESPECIALISTAS) + ("consolidar", "escalar_humano"))
    g.add_node("escalar_humano", no_escalar_humano, destinations=("roteador", "consolidar"))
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
    s = json.loads(re.search(r"SITUACAO: (\{.*\})", texto).group(1))
    proximo = proximo_padrao(s)
    skill = skill_para(proximo, s, "", _cartoes()) if proximo != "concluir" else ""
    return {"proximo": proximo, "skill": skill, "justificativa": "[modo demonstração] ordem padrão"}
