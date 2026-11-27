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
    "consenso": {"tech_lead", "lider_engenharia"},  # versão hierárquica (F7.5): o consenso é calculado na célula de engenharia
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
    "gerador": {"demanda", "especificacao", "arquitetura", "pareceres", "consenso", "aprovacoes"},
    "revisor": {"especificacao", "arquitetura", "codigo"},
    "qa": {"especificacao", "codigo"},
    "seguranca": {"demanda", "codigo"},
    "documentacao": {"especificacao", "arquitetura", "codigo"},
    "avaliador_auditor": {"demanda", "especificacao", "codigo", "pareceres", "consenso", "documentacao"},
    "entrega": {"demanda", "especificacao", "estimativa", "codigo", "documentacao", "aprovacoes"},
    # versão hierárquica (F7.5): o líder recebe o que os membros da célula leem, mais o que já ficou pronto na célula
    "lider_planejamento": {"demanda", "triagem", "especificacao", "arquitetura", "estimativa"},
    "lider_engenharia": {"demanda", "especificacao", "arquitetura", "aprovacoes", "codigo", "pareceres", "consenso"},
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


NOVO_QUADRO = {"_novo_quadro": True}  # marcador: numa lista de escritas, recomeça o quadro (demanda nova)


def escrita(autor: str, secao: str, valor: Any) -> dict:
    """Escrita no quadro como dicionário (o checkpoint guarda só tipos simples)."""
    return EscritaQuadro(autor=autor, secao=secao, valor=valor).model_dump(mode="json")


def ler_quadro(valor: Union[QuadroFabrica, dict, None]) -> QuadroFabrica:
    if isinstance(valor, QuadroFabrica):
        return valor
    return QuadroFabrica.model_validate(valor or {})


def escrever_no_quadro(atual: Union[QuadroFabrica, dict, None], novas: Any) -> dict:
    """Reducer da chave "quadro". Aceita escritas (dict ou EscritaQuadro), um quadro inteiro ou uma lista que
    comece com NOVO_QUADRO. Devolve o quadro validado como dicionário: o checkpoint (local ou do Agent
    Server) guarda só tipos simples."""
    dados = ler_quadro(atual).model_dump(mode="json")
    if novas is None:
        return dados
    if isinstance(novas, QuadroFabrica):
        return novas.model_dump(mode="json")
    itens = list(novas) if isinstance(novas, list) else [novas]
    for item in itens:
        if isinstance(item, QuadroFabrica) or item == NOVO_QUADRO:
            dados = (item if isinstance(item, QuadroFabrica) else QuadroFabrica()).model_dump(mode="json")
            continue
        e = item if isinstance(item, EscritaQuadro) else EscritaQuadro.model_validate(item)
        autorizar(e)
        if e.secao in SECOES_ACUMULATIVAS:
            dados[e.secao].append(e.valor)
        elif e.secao.startswith("pareceres."):
            dados["pareceres"][e.secao.split(".", 1)[1]] = e.valor
        else:
            dados[e.secao] = e.valor
        dados["historico"].append({"autor": e.autor, "secao": e.secao, "em": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return QuadroFabrica.model_validate(dados).model_dump(mode="json")


def fatia_para(quadro: Union[QuadroFabrica, dict, None], agente: str) -> dict:
    """Só as seções que o contrato do agente permite ler (o supervisor manda isto na mensagem A2A)."""
    q = ler_quadro(quadro)
    return {s: getattr(q, s) for s in sorted(LEITURAS.get(agente, set())) if getattr(q, s) not in (None, [], {})}


class EstadoFabrica(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    quadro: Annotated[dict, escrever_no_quadro]
    demanda_id: NotRequired[str]
