"""Agente Arquiteto: propõe a solução técnica e registra a decisão no formato ADR do MAN-07."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.especialista import construir_especialista
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas.catalogo import comparar_versoes, consultar_pypi
from fabrica_agentica.ferramentas.repositorio import FERRAMENTAS_LEITURA
from fabrica_agentica.mcp_servidores.cliente import ferramentas_de
from fabrica_agentica.memoria import store
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="arquiteto",
    titulo="Arquiteto",
    descricao="Propõe a solução técnica de uma especificação, lendo o código atual e as ADRs do manual, e registra a decisão no formato ADR (MAN-07).",
    skills=[
        Skill(id="propor_solucao", nome="Propor solução", descricao="Desenho da solução, componentes e arquivos que o Gerador deve criar ou alterar"),
        Skill(id="registrar_adr", nome="Registrar ADR", descricao="Decisão no formato do MAN-07: contexto, decisão, alternativas e consequências"),
    ],
    secao_quadro="arquitetura",
)

SISTEMA = """Você é o agente Arquiteto da AI Software Factory (NovaForja Software, empresa fictícia).
Sua responsabilidade é propor a solução técnica para a especificação recebida e registrar a decisão como ADR no
formato do MAN-07 (título, status "proposta", contexto, decisão, alternativas consideradas e consequências).

Como trabalhar:
1. Consulte o manual com buscar_manual_engenharia: ADRs já aceitas (MAN-07) e padrões (MAN-02) que a solução precisa respeitar.
2. Ache no código atual onde a regra se encaixa com buscar_codigo_sandbox (busca semântica por função e classe) e leia os
   arquivos relevantes no repositório sandbox (listar_arquivos_repositorio e ler_arquivo_repositorio), para que a solução
   se encaixe no que já existe: mesmos módulos, mesmo estilo, mesmas dependências.
3. Se a solução exigir biblioteca nova, confirme a versão estável com consultar_pypi e a regra de defasagem com comparar_versoes.
4. Liste os arquivos que o Gerador deve criar ou alterar, com caminhos reais do repositório.
Fora do seu escopo: escrever o código, estimar pontos e alocar pessoas."""


class Biblioteca(BaseModel):
    nome: str
    versao: str
    motivo: str


class DecisaoArquitetura(BaseModel):
    titulo: str = Field(description="Título do ADR, ex.: 'ADR proposta — estorno de pagamentos no PagaFacil'")
    status: Literal["proposta"] = "proposta"
    contexto: str
    decisao: str
    alternativas_consideradas: list[str]
    consequencias: list[str]
    adrs_relacionados: list[str] = Field(description="ADRs do MAN-07 que a decisão segue ou afeta (ex.: ADR-004)")
    componentes_afetados: list[str]
    arquivos_previstos: list[str] = Field(description="Caminhos no repositório que o Gerador deve criar ou alterar")
    bibliotecas_novas: list[Biblioteca] = Field(default_factory=list)


def construir():
    return construir_especialista(CARTAO, SISTEMA, [*ferramentas_de(["buscar_manual_engenharia", "buscar_codigo_sandbox"]), *FERRAMENTAS_LEITURA, consultar_pypi, comparar_versoes], DecisaoArquitetura,
                                  memoria=[("ADRS JÁ ACEITAS NESTE PROJETO (mantenha a coerência ou justifique a mudança)", store.NS_ADRS)])


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("DecisaoArquitetura")
def _adr_demo(texto: str) -> dict:
    projeto = roteiro.extrair_projeto(texto) or "PagaFacil"
    return {
        "titulo": f"ADR proposta — nova funcionalidade no {projeto}",
        "status": "proposta",
        "contexto": "A demanda acrescenta uma regra de negócio ao serviço existente, que já segue o ADR-004 (FastAPI com Pydantic).",
        "decisao": "Implementar a regra num módulo novo dentro do serviço atual, exposto por rota FastAPI, sem dependência nova.",
        "alternativas_consideradas": ["Serviço separado (rejeitada: acoplamento e custo operacional sem ganho)"],
        "consequencias": ["Os testes do serviço passam a cobrir a regra nova", "Nenhuma biblioteca nova no inventário"],
        "adrs_relacionados": ["ADR-004"],
        "componentes_afetados": ["API"],
        "arquivos_previstos": ["pagafacil/app/main.py", "pagafacil/tests/"],
        "bibliotecas_novas": [],
    }
