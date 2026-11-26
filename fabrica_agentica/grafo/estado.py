"""Estado compartilhado da fábrica: o quadro (Blackboard) que o supervisor mantém.

Cada seção tem um único dono que pode escrever nela (ver PERMISSOES). Um agente escreve devolvendo
`EscritaQuadro` na chave "quadro" do estado; o reducer `escrever_no_quadro` confere a permissão, grava e
registra quem escreveu o quê e quando. Escrita fora da própria seção levanta `EscritaNaoPermitida`: é o
guardrail do risco "estado compartilhado inconsistente" do plano de evolução.

O que fica PRIVADO de cada especialista (raciocínio, observações de ferramentas) não entra aqui: fica na
thread dele no Agent Server. Só o artefato final volta ao quadro.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Optional, TypedDict, Union

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from typing_extensions import NotRequired

HUMANO = "humano"

# seção -> quem pode escrever
PERMISSOES: dict[str, set[str]] = {
    "demanda": {"tech_lead"},
    "triagem": {"tech_lead"},
    "especificacao": {"requisitos"},
    "arquitetura": {"arquiteto"},
    "estimativa": {"estimador"},
    "codigo": {"gerador"},
    "pareceres.revisor": {"revisor"},
    "pareceres.qa": {"qa"},
    "pareceres.seguranca": {"seguranca"},
    "consenso": {"tech_lead"},
    "documentacao": {"documentacao"},
    "auditoria": {"avaliador_auditor"},
    "aprovacoes": {HUMANO},
    "entrega": {"entrega"},
    "custos": {"*"},  # qualquer agente, só por acréscimo
}
SECOES_ACUMULATIVAS = {"aprovacoes", "custos"}

# agente -> seções que ele recebe do supervisor (o contrato de leitura)
LEITURAS: dict[str, set[str]] = {
    "requisitos": {"demanda", "triagem"},
    "arquiteto": {"demanda", "especificacao"},
    "estimador": {"demanda", "especificacao", "arquitetura"},
    "gerador": {"demanda", "especificacao", "arquitetura", "pareceres", "consenso"},
    "revisor": {"especificacao", "arquitetura", "codigo"},
    "qa": {"especificacao", "codigo"},
    "seguranca": {"codigo"},
    "documentacao": {"especificacao", "arquitetura", "codigo"},
    "avaliador_auditor": {"demanda", "especificacao", "codigo", "pareceres", "consenso", "documentacao"},
    "entrega": {"especificacao", "estimativa", "codigo", "documentacao", "aprovacoes"},
}


class EscritaNaoPermitida(PermissionError):
    pass


class EscritaQuadro(BaseModel):
    autor: str = Field(description="assistant_id do agente que escreve, ou 'humano'")
    secao: str = Field(description="Seção do quadro; pareceres usam 'pareceres.<agente>'")
    valor: Any


class RegistroEscrita(BaseModel):
    autor: str
    secao: str
    em: str


class QuadroFabrica(BaseModel):
    demanda: Optional[dict] = None
    triagem: Optional[dict] = None
    especificacao: Optional[dict] = None
    arquitetura: Optional[dict] = None
    estimativa: Optional[dict] = None
    codigo: Optional[dict] = None
    pareceres: dict[str, dict] = Field(default_factory=dict)
    consenso: Optional[dict] = None
    documentacao: Optional[dict] = None
    auditoria: Optional[dict] = None
    aprovacoes: list[dict] = Field(default_factory=list)
    entrega: Optional[dict] = None
    custos: list[dict] = Field(default_factory=list)
    historico: list[RegistroEscrita] = Field(default_factory=list)


def autorizar(escrita: EscritaQuadro) -> None:
    donos = PERMISSOES.get(escrita.secao)
    if donos is None:
        raise EscritaNaoPermitida(f"Seção inexistente no quadro: {escrita.secao!r}")
    if "*" not in donos and escrita.autor not in donos:
        raise EscritaNaoPermitida(f"{escrita.autor!r} não pode escrever em {escrita.secao!r} (dono: {', '.join(sorted(donos))})")


def escrever_no_quadro(
    atual: Optional[QuadroFabrica],
    novas: Union[QuadroFabrica, EscritaQuadro, list[EscritaQuadro], None],
) -> QuadroFabrica:
    """Reducer da chave "quadro". Aceita um quadro inteiro (inicialização) ou escritas."""
    atual = atual or QuadroFabrica()
    if novas is None:
        return atual
    if isinstance(novas, QuadroFabrica):
        return novas
    escritas = [novas] if isinstance(novas, EscritaQuadro) else list(novas)
    dados = atual.model_dump()
    for e in escritas:
        e = e if isinstance(e, EscritaQuadro) else EscritaQuadro.model_validate(e)
        autorizar(e)
        if e.secao in SECOES_ACUMULATIVAS:
            dados[e.secao].append(e.valor)
        elif e.secao.startswith("pareceres."):
            dados["pareceres"][e.secao.split(".", 1)[1]] = e.valor
        else:
            dados[e.secao] = e.valor
        dados["historico"].append({"autor": e.autor, "secao": e.secao, "em": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return QuadroFabrica.model_validate(dados)


def fatia_para(quadro: QuadroFabrica, agente: str) -> dict:
    """Só as seções que o contrato do agente permite ler (o supervisor manda isto na mensagem A2A)."""
    return {s: getattr(quadro, s) for s in sorted(LEITURAS.get(agente, set())) if getattr(quadro, s) not in (None, [], {})}


class EstadoFabrica(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    quadro: Annotated[QuadroFabrica, escrever_no_quadro]
    demanda_id: NotRequired[str]
