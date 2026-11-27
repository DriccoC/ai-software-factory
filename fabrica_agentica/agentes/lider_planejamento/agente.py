"""Líder de Planejamento (F7.5): coordena Requisitos, Arquiteto e Estimador e devolve o plano consolidado.

O Tech Lead da versão hierárquica chama este líder por um AgentTool, uma vez por demanda. Cada membro contribui no
sub-quadro da célula quando o gatilho dele está ativo, pelo controlador do Blackboard (grafo/controle.py): o
Requisitos especifica, o Arquiteto projeta, e o Estimador espera a arquitetura, porque a lê. Perguntas do Requisitos
(input-required) sobem ao Tech Lead e voltam com a resposta.
"""

from __future__ import annotations

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.coordenador import Celula, EstadoCoordenador, construir_coordenador
from fabrica_agentica.grafo.controle import FonteConhecimento
from fabrica_agentica.grafo.estado import LEITURAS, ler_quadro
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="lider_planejamento",
    titulo="Líder de Planejamento",
    descricao="Coordena a célula de planejamento: especificação (Requisitos), arquitetura (Arquiteto) e estimativa com capacidade da sprint (Estimador). Devolve o plano consolidado.",
    skills=[Skill(id="planejar_demanda", nome="Planejar demanda", descricao="Especificação, ADR e estimativa da demanda, coordenando os três especialistas")],
    secao_quadro="celula",
)
MEMBROS = ["requisitos", "arquiteto", "estimador"]
FONTES = [FonteConhecimento(m, frozenset(LEITURAS[m]), frozenset({s}), i)
          for i, (m, s) in enumerate([("requisitos", "especificacao"), ("arquiteto", "arquitetura"), ("estimador", "estimativa")], start=1)]
SECOES = {"requisitos": "especificacao", "arquiteto": "arquitetura", "estimador": "estimativa"}


def situacao(estado: EstadoCoordenador) -> dict:
    q = ler_quadro(estado.get("quadro"))
    return {"preenchidas": [s for s in SECOES.values() if getattr(q, s)],
            "ja_atuaram": [p["agente"] for p in estado.get("trajetoria") or [] if p.get("agente")]}


def gatilho(membro: str, s: dict) -> bool:
    if membro in s["ja_atuaram"] or SECOES[membro] in s["preenchidas"]:
        return False
    return membro == "requisitos" or "especificacao" in s["preenchidas"]


def skill_de(membro: str, s: dict) -> str:
    return {"requisitos": "especificar_demanda", "arquiteto": "propor_solucao", "estimador": "estimar_esforco"}[membro]


CELULA = Celula(cartao=CARTAO, membros=MEMBROS, fontes=FONTES, gatilho=gatilho, situacao=situacao, skill_de=skill_de)


def construir(transporte=None):
    return construir_coordenador(CELULA, transporte)


grafo = para_servidor(construir().compile(), CARTAO.nome)
