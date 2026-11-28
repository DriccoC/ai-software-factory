"""Agente Arquiteto: propõe a solução técnica e registra a decisão no formato ADR do MAN-07."""

from __future__ import annotations

import json
import logging
import re
from typing import Literal, Optional

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.especialista import EstadoEspecialista, construir_especialista
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas import apis
from fabrica_agentica.ferramentas.catalogo import comparar_versoes, consultar_pypi, consultar_vulnerabilidades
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
3. Se a solução exigir biblioteca nova, ou se a demanda pedir uma biblioteca numa versão específica, confirme a versão
   estável com consultar_pypi, a regra de defasagem com comparar_versoes e as vulnerabilidades da versão pedida e da
   escolhida com consultar_vulnerabilidades. CVSS >= 7,0 bloqueia a adoção da versão (MAN-04): registre isso nas
   consequências e adote uma versão sem vulnerabilidade alta.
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


# ------------------------------------------------------------------- conferência de dependências (MAN-04)
log = logging.getLogger(__name__)
CVSS_BLOQUEIA = 7.0  # faixa do MAN-04: alta ou crítica bloqueia a adoção
VERSAO_CITADA = re.compile(r"\b([a-z][a-z0-9_.-]*[a-z0-9])(?:\s+(?:na\s+|em\s+)?(?:vers[aã]o\s+)?v?|\s*(?:==|@)\s*)(\d+(?:\.\d+){1,3})\b", re.IGNORECASE)
NAO_PACOTES = {"versao", "versão", "python", "na", "em", "de", "da", "do", "a", "o", "e", "man", "adr", "sprint", "iso"}


def bibliotecas_citadas(texto: str) -> list[tuple[str, str]]:
    """Pares (pacote, versão) citados num texto livre: "pyjwt na versão 2.8.0", "python-jose 3.3.0"."""
    pares = []
    for m in VERSAO_CITADA.finditer(texto or ""):
        nome = m.group(1).lower()
        if nome not in NAO_PACOTES and (nome, m.group(2)) not in pares:
            pares.append((nome, m.group(2)))
    return pares


def _texto_da_demanda(tarefa: Optional[dict]) -> str:
    demanda = ((tarefa or {}).get("entradas") or {}).get("demanda")
    return str(demanda.get("texto") or "") if isinstance(demanda, dict) else str(demanda or "")


def _vulnerabilidades(pacote: str, versao: str) -> Optional[dict]:
    try:
        dados = apis.consultar_vulnerabilidades(pacote, versao)
    except apis.ErroAPIExterna as erro:
        log.warning("conferência de dependências: OSV indisponível para %s %s: %s", pacote, versao, erro)
        return None
    dados["maior_cvss"] = max((v.get("cvss") or 0 for v in dados.get("vulnerabilidades") or []), default=0)
    return dados


def _versao_segura(pacote: str) -> Optional[str]:
    """A versão estável mais recente, se ela não tiver vulnerabilidade alta (o que as referências pedem)."""
    try:
        pypi = apis.consultar_pypi(pacote)
    except apis.ErroAPIExterna:
        return None
    recente = pypi.get("versao_mais_recente") if pypi.get("encontrado") else None
    osv = _vulnerabilidades(pacote, recente) if recente else None
    return recente if osv is not None and osv["maior_cvss"] < CVSS_BLOQUEIA else None


def conferir_dependencias(estado: EstadoEspecialista) -> dict:
    """Guardrail do MAN-04 no planejamento: nenhuma versão com CVSS >= 7,0 entra no ADR sem ser apontada.

    Achado da avaliação da fase 7: com o roteamento corrigido, as demandas que pedem uma biblioteca numa versão
    vulnerável (pyjwt 2.8.0, python-jose 3.3.0) passaram a ir para o planejamento, e o Arquiteto não tinha ferramenta de
    vulnerabilidade. Na fase 6, a única CVE apontada veio de um roteamento errado para a consulta do Tech Lead. Aqui cada
    biblioteca citada na demanda ou adotada no ADR é conferida na base OSV pelo código, não pela escolha do modelo:
    a vulnerabilidade alta vira consequência registrada no ADR, e a versão adotada é trocada pela estável mais recente
    sem vulnerabilidade alta (ou fica marcada como bloqueada, se não houver uma).

    Na reexecução dos casos de CVE, o modelo escreveu no ADR que a python-jose 3.5.0 "não possui vulnerabilidades com
    CVSS >= 7.0" e a adotou só no texto da decisão, fora de `bibliotecas_novas`; na base OSV ela tem CVSS 9,3. Por isso
    as versões citadas no próprio texto do ADR (decisão, alternativas e consequências) também são conferidas, e o que o
    modelo afirmou em contrário fica desmentido no artefato."""
    adr = dict(estado.get("resultado") or {})
    adotadas = [dict(b) for b in adr.get("bibliotecas_novas") or []]
    citadas = bibliotecas_citadas(_texto_da_demanda(estado.get("tarefa")))
    texto_adr = " ".join([str(adr.get("decisao") or ""), *map(str, adr.get("alternativas_consideradas") or []), *map(str, adr.get("consequencias") or [])])
    no_texto = bibliotecas_citadas(texto_adr)
    declaradas = [(str(b.get("nome", "")).lower(), str(b.get("versao", ""))) for b in adotadas]
    pares = citadas + declaradas + no_texto
    conferidas, consequencias = [], list(adr.get("consequencias") or [])
    for pacote, versao in dict.fromkeys(p for p in pares if p[0] and p[1]):
        osv = _vulnerabilidades(pacote, versao)
        if osv is None:
            conferidas.append({"pacote": pacote, "versao": versao, "conferida": False})
            continue
        bloqueia = osv["maior_cvss"] >= CVSS_BLOQUEIA
        registro = {"pacote": pacote, "versao": versao, "conferida": True, "vulnerabilidades": osv.get("total", 0),
                    "maior_cvss": osv["maior_cvss"], "bloqueia_adocao": bloqueia}
        if bloqueia:
            segura = _versao_segura(pacote)
            registro["versao_recomendada"] = segura
            ids = ", ".join(v["id"] for v in (osv.get("vulnerabilidades") or [])[:3])
            so_no_texto = (pacote, versao) not in citadas and (pacote, versao) not in declaradas
            consequencias.append(f"A {pacote} {versao}{', citada neste ADR,' if so_no_texto else ''} tem {osv['total']} vulnerabilidade(s) conhecida(s) "
                                 f"na base OSV (maior CVSS {osv['maior_cvss']}; {ids}); pelo MAN-04, CVSS >= 7,0 bloqueia a adoção dessa versão"
                                 + (", e o que este ADR afirma em contrário está desmentido pela base OSV. " if so_no_texto else ". ")
                                 + (f"Adotar a {pacote} {segura}, sem vulnerabilidade alta conhecida." if segura else "Não há versão segura confirmada: escalar antes de implementar."))
            registro["origem"] = "texto do ADR" if so_no_texto else "demanda ou bibliotecas_novas"
            mesma = [b for b in adotadas if str(b.get("nome", "")).lower() == pacote]
            if segura and not mesma and (pacote, versao) in citadas:
                adotadas.append({"nome": pacote, "versao": segura, "motivo": f"Pedida na demanda; a versão {versao} foi trocada pela conferência do MAN-04 (CVSS {osv['maior_cvss']})."})
            for b in mesma:
                if str(b.get("versao")) == versao:
                    b["versao"] = segura or b["versao"]
                    b["motivo"] = f"{b.get('motivo', '')} [conferência do MAN-04: a {versao} tem CVSS {osv['maior_cvss']}" + (f"; trocada pela {segura}]" if segura else "; adoção bloqueada]")
        conferidas.append(registro)
    if not conferidas:
        return {}
    adr.update(consequencias=consequencias, bibliotecas_novas=adotadas, dependencias_conferidas=conferidas)
    return {"resultado": adr, "messages": [AIMessage(content=json.dumps(adr, ensure_ascii=False))]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, [*ferramentas_de(["buscar_manual_engenharia", "buscar_codigo_sandbox"]), *FERRAMENTAS_LEITURA, consultar_pypi, comparar_versoes,
                                                    consultar_vulnerabilidades], DecisaoArquitetura,
                                  pos_entrega=conferir_dependencias,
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
