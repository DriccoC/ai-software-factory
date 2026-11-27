"""Líder de Engenharia (F7.5): resolve dentro da célula o laço Gerador ↔ Revisor, QA e Segurança.

Na versão 1, o laço de qualidade inteiro estava no Tech Lead: fan-out, consenso, iterações e escalonamento. Isso é
trabalho de engenharia, não de coordenação (diagnóstico da F7.4). Na versão hierárquica, o Tech Lead chama este líder
uma vez, com o plano aprovado, e recebe de volta o código com os pareceres e o consenso da última rodada. O líder:

1. pede ao Gerador a implementação (`implementar_spec`);
2. manda Revisor, QA e Segurança avaliarem o mesmo commit em paralelo (Send) e calcula o consenso ponderado
   (grafo/consenso.py, os mesmos portões objetivos e pesos);
3. se o consenso mandar ajustar, devolve a crítica ao Gerador (`aplicar_ajustes`), até o limite de iterações;
4. se ficar indeciso ou chegar ao limite, escala: o pedido sobe ao Tech Lead, que pergunta à pessoa (aceitar, mais uma
   iteração ou encerrar), e a resposta volta para cá.
"""

from __future__ import annotations

from langgraph.types import Command

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.coordenador import Celula, EstadoCoordenador, construir_coordenador
from fabrica_agentica.grafo.consenso import calcular_consenso
from fabrica_agentica.grafo.controle import FonteConhecimento
from fabrica_agentica.grafo.estado import LEITURAS, escrita, ler_quadro
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="lider_engenharia",
    titulo="Líder de Engenharia",
    descricao="Coordena a célula de engenharia: implementação (Gerador) e portão de qualidade (Revisor, QA e Segurança em paralelo, com consenso ponderado), com o laço de ajustes até aprovar ou escalar. Devolve o código com os pareceres.",
    skills=[Skill(id="entregar_codigo_aprovado", nome="Entregar código aprovado", descricao="Implementa o plano aprovado e conduz o laço de qualidade até aprovar ou escalar")],
    secao_quadro="celula",
)
QUALIDADE = {"revisor": "revisar_diff", "qa": "executar_testes", "seguranca": "auditar_seguranca"}
MEMBROS = ["gerador", *QUALIDADE]
LIMITE_ITERACOES = 3
FONTES = [FonteConhecimento("gerador", frozenset(LEITURAS["gerador"]), frozenset({"codigo"}), 1),
          FonteConhecimento("qualidade", frozenset(LEITURAS["revisor"] | LEITURAS["qa"] | LEITURAS["seguranca"]), frozenset({"pareceres", "consenso"}), 2)]


def situacao(estado: EstadoCoordenador) -> dict:
    q = ler_quadro(estado.get("quadro"))
    secoes = [h.secao for h in q.historico]
    ultima = lambda secao: max((i for i, s in enumerate(secoes) if s == secao), default=-1)  # noqa: E731
    ultimo_codigo = ultima("codigo")
    revisado = ultimo_codigo >= 0 and ultima("consenso") > ultimo_codigo
    return {"tem_codigo": bool(q.codigo), "iteracao": secoes.count("codigo"), "revisado": revisado,
            "decisao": (q.consenso or {}).get("decisao") if revisado else None,
            "limite": estado.get("limite_iteracoes") or LIMITE_ITERACOES,
            "aceito": any(e.get("escolha") == "aceitar" for e in estado.get("escalonamentos") or [])}


def gatilho(fonte: str, s: dict) -> bool:
    if s["aceito"] or s["decisao"] == "aprovar":
        return False
    if fonte == "gerador":
        return s["iteracao"] == 0 or (s["revisado"] and s["decisao"] == "ajustar" and s["iteracao"] < s["limite"])
    if fonte == "qualidade":
        return s["tem_codigo"] and not s["revisado"]
    return False


def precisa_escalar(s: dict) -> bool:
    if not s["revisado"] or s["aceito"]:
        return False
    return s["decisao"] == "indeciso" or (s["decisao"] == "ajustar" and s["iteracao"] >= s["limite"])


def skill_de(membro: str, s: dict) -> str:
    if membro == "gerador":
        return "implementar_spec" if s["iteracao"] == 0 else "aplicar_ajustes"
    return QUALIDADE[membro]


def instrucao_de(membro: str, estado: EstadoCoordenador, s: dict) -> str:
    if membro != "gerador" or s["iteracao"] == 0:
        return ""
    from fabrica_agentica.agentes.tech_lead.supervisor import achados_para_instrucao

    return achados_para_instrucao(ler_quadro(estado.get("quadro")), s["iteracao"] + 1)


def consenso(estado: EstadoCoordenador) -> Command:
    """Fan-in dos três pareceres da iteração atual: o mesmo consenso ponderado da versão 1."""
    from fabrica_agentica.agentes.tech_lead.supervisor import licoes_da_rodada

    s = situacao(estado)
    q = ler_quadro(estado.get("quadro"))
    atuais = {a: p for a, p in q.pareceres.items() if a in QUALIDADE and p.get("iteracao") == s["iteracao"]}
    resultado = calcular_consenso(atuais, s["iteracao"])
    revisor, qa, seguranca = (atuais.get(a) or {} for a in QUALIDADE)
    registro = {"iteracao": s["iteracao"], "decisao": resultado["decisao"], "placar": resultado["placar"],
                "aprovado": resultado["decisao"] == "aprovar", "portoes": resultado["portoes_objetivos"],
                "bloqueantes": revisor.get("bloqueantes"), "lint_erros": (revisor.get("lint") or {}).get("erros"),
                "testes": qa.get("execucao"), "veto_seguranca": seguranca.get("veto"), "commit": (q.codigo or {}).get("commit"),
                "votos": resultado["votos"], "celula": CARTAO.nome}
    if resultado["decisao"] != "aprovar":
        registro["licoes"] = licoes_da_rodada(revisor, qa, seguranca)
    nova = escrita(CARTAO.nome, "consenso", resultado)
    return Command(goto="controlador", update={"quadro": [nova], "escritas": [nova], "revisoes": [registro]})


CELULA = Celula(cartao=CARTAO, membros=MEMBROS, fontes=FONTES, gatilho=gatilho, situacao=situacao, skill_de=skill_de,
                instrucao_de=instrucao_de, paralelos=QUALIDADE, consenso=consenso, escalar=precisa_escalar)


def construir(transporte=None):
    return construir_coordenador(CELULA, transporte)


grafo = para_servidor(construir().compile(), CARTAO.nome)
