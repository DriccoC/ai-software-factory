"""Agente Requisitos: demanda -> épico, histórias com critérios Gherkin, tarefas e requisitos não funcionais."""

from __future__ import annotations

import re

from langchain_core.messages import HumanMessage
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.base.especialista import construir_especialista
from fabrica_agentica.demo import roteiro
from fabrica_agentica.esquemas import PlanoTrabalho
from fabrica_agentica.ferramentas.catalogo import decompor_demanda
from fabrica_agentica.mcp_servidores.cliente import ferramentas_de
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="requisitos",
    titulo="Requisitos",
    descricao="Transforma uma demanda em especificação: épico, histórias de usuário com critérios Gherkin, estimativa Fibonacci, tarefas e normas aplicáveis (MAN-06).",
    skills=[
        Skill(id="especificar_demanda", nome="Especificar demanda", descricao="Gera a especificação (PlanoTrabalho e requisitos não funcionais) de uma demanda nova"),
        Skill(id="esclarecer_requisito", nome="Esclarecer requisito", descricao="Pede ao solicitante o dado que falta (estado input-required do A2A)"),
    ],
    secao_quadro="especificacao",
)

SISTEMA = """Você é o agente Requisitos da AI Software Factory (NovaForja Software, empresa fictícia).
Sua única responsabilidade é transformar a demanda recebida em especificação:
- um épico com 2 a 5 histórias de usuário independentes (INVEST), no formato "Como <papel>, quero <ação>, para <benefício>";
- 2 a 4 critérios de aceite em Gherkin por história (Dado/Quando/Então);
- estimativa em Fibonacci de no máximo 8 pontos por história (MAN-06 §2) e tarefas de até um dia;
- requisitos não funcionais e as normas do Manual de Engenharia que se aplicam (MAN-01 a MAN-07).

Como trabalhar: use buscar_manual_engenharia para descobrir as normas aplicáveis (Definição de Pronto, autenticação,
dependências, LGPD) e depois decompor_demanda, passando no contexto as normas encontradas e os chamados já existentes
da triagem, para não duplicar trabalho que já está aberto.
Fora do seu escopo: escrever código, escolher a arquitetura e calcular a capacidade da sprint (são de outros agentes)."""


class Especificacao(BaseModel):
    projeto: str = Field(description="Projeto da demanda: Portal, PagaFacil ou AppCampo")
    plano: PlanoTrabalho
    requisitos_nao_funcionais: list[str] = Field(description="Segurança, desempenho, observabilidade, LGPD, acessibilidade etc.")
    normas_aplicaveis: list[str] = Field(description="Normas do manual que se aplicam, com o motivo (ex.: 'MAN-02: padrões de código Python')")
    perguntas_em_aberto: list[str] = Field(description="O que ainda precisa ser confirmado com o solicitante")


def verificar_projeto(estado: EstadoEspecialista) -> dict:
    """Sem projeto não há especificação: pausa e pergunta (no A2A, a tarefa fica em input-required)."""
    demanda = ((estado.get("tarefa") or {}).get("entradas") or {}).get("demanda") or {}
    if demanda.get("projeto") or roteiro.extrair_projeto(demanda.get("texto", "")):
        return {}
    if any(isinstance(m, HumanMessage) and str(m.content).startswith("RESPOSTA DO SOLICITANTE") for m in estado["messages"]):
        return {}
    resposta = interrupt({"pergunta": "Para qual projeto é esta demanda: Portal, PagaFacil ou AppCampo?", "campo": "projeto", "agente": CARTAO.nome})
    return {"messages": [HumanMessage(content=f"RESPOSTA DO SOLICITANTE (projeto): {resposta}")]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, [*ferramentas_de(["buscar_manual_engenharia"]), decompor_demanda], Especificacao,
                                  nos_preparo=[("verificar_projeto", verificar_projeto)])


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("Especificacao")
def _especificacao_demo(texto: str) -> dict:
    projeto = roteiro.extrair_projeto(texto) or "PagaFacil"
    demanda = re.search(r'"texto": "([^"]+)"', texto)
    return {
        "projeto": projeto,
        "plano": roteiro.ESTRUTURADORES["PlanoTrabalho"](f"DEMANDA: {demanda.group(1) if demanda else texto[-300:]}"),
        "requisitos_nao_funcionais": ["Logs estruturados em JSON sem dados pessoais (MAN-02 §4)", "Testes automatizados para cada critério de aceite"],
        "normas_aplicaveis": ["MAN-01: Definição de Pronto", "MAN-02: padrões de código Python", "MAN-06: estimativa e decomposição"],
        "perguntas_em_aberto": [],
    }
