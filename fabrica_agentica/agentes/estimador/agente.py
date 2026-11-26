"""Agente Estimador: confere a estimativa, calcula a capacidade da sprint e sugere a alocação do time."""

from __future__ import annotations

import re
from typing import Optional

from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.especialista import construir_especialista
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas.catalogo import calcular_capacidade_sprint, consultar_backlog_sql, consultar_feriados

CARTAO = CartaoAgente(
    nome="estimador",
    titulo="Estimador",
    descricao="Confere a estimativa das histórias (MAN-06), calcula a capacidade da sprint pela fórmula do manual e sugere quem do time assume cada história.",
    skills=[
        Skill(id="estimar_esforco", nome="Estimar esforço", descricao="Total de pontos, saldo da sprint e se o plano cabe"),
        Skill(id="sugerir_alocacao", nome="Sugerir alocação", descricao="Quem do time assume cada história, com justificativa"),
    ],
    secao_quadro="estimativa",
    papel_modelo="auxiliar",
)

SISTEMA = """Você é o agente Estimador da AI Software Factory (NovaForja Software, empresa fictícia).
Responsabilidades:
1. Conferir as estimativas das histórias recebidas: Fibonacci, no máximo 8 pontos por história (MAN-06 §2).
2. Calcular a capacidade da sprint alvo SEMPRE com calcular_capacidade_sprint (nunca de cabeça). Se o projeto não tiver
   sprint planejada, use a sprint em andamento para mostrar o saldo e recomende backlog ou próxima sprint.
3. Dizer se o total cabe no saldo disponível.
4. Sugerir quem assume cada história, consultando com consultar_backlog_sql os desenvolvedores (papel, senioridade) e
   as alocações da sprint.
Fora do seu escopo: alterar as histórias, escolher a arquitetura e escrever código."""


class AlocacaoHistoria(BaseModel):
    historia: str
    pontos: int
    responsavel: str
    justificativa: str


class Estimativa(BaseModel):
    projeto: str
    sprint_alvo: Optional[int] = Field(description="Número da sprint considerada, ou null se a recomendação for o backlog")
    total_pontos: int
    capacidade_liquida: Optional[int] = None
    saldo_disponivel: Optional[int] = None
    cabe_na_sprint: bool
    recomendacao: str
    alocacoes: list[AlocacaoHistoria]
    alertas: list[str] = Field(default_factory=list, description="Histórias acima de 8 pontos, saldo negativo, ausências etc.")


def construir():
    return construir_especialista(CARTAO, SISTEMA, [calcular_capacidade_sprint, consultar_backlog_sql, consultar_feriados], Estimativa)


grafo = construir().compile()


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("Estimativa")
def _estimativa_demo(texto: str) -> dict:
    projeto = roteiro.extrair_projeto(texto) or "PagaFacil"
    pontos = [int(p) for p in re.findall(r'"pontos":\s*(\d+)', texto)]
    saldo = re.search(r'"saldo_disponivel":\s*(-?\d+)', texto)
    liquida = re.search(r'"capacidade_liquida":\s*(\d+)', texto)
    sprint = re.search(r'"sprint":\s*(\d+)', texto)
    total = sum(pontos[:5])
    cabe = bool(saldo) and total <= int(saldo.group(1))
    return {
        "projeto": projeto,
        "sprint_alvo": int(sprint.group(1)) if sprint else None,
        "total_pontos": total,
        "capacidade_liquida": int(liquida.group(1)) if liquida else None,
        "saldo_disponivel": int(saldo.group(1)) if saldo else None,
        "cabe_na_sprint": cabe,
        "recomendacao": "Cabe na sprint." if cabe else "Não cabe no saldo da sprint: registrar no backlog e planejar na próxima.",
        "alocacoes": [],
        "alertas": [] if cabe else ["Saldo insuficiente ou sprint planejada inexistente"],
    }
