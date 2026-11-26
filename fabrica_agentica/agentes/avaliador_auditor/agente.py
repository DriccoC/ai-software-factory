"""Agente Avaliador / Auditor: Instruction Fidelity Auditing antes da entrega (e juiz offline na fase 6).

Skill `auditar_fidelidade`: lista as instruções originais da demanda e confere, uma a uma, se a entrega as
respeita. Duas fontes:
- instruções da DEMANDA e da ESPECIFICAÇÃO (critérios de aceite, normas aplicáveis): o modelo confere contra o
  código da branch, com evidência;
- instruções de PROCESSO da fábrica: conferidas de forma determinística em `conferir_processo` (código revisado
  e aprovado pelo consenso, documentado, nada fora da pasta do projeto, nada publicado antes da autorização
  humana, arquivos declarados pelo Gerador iguais aos do git).
O relatório aparece na tela de autorização da entrega (H2): a pessoa decide vendo o que foi e o que não foi cumprido.
"""

from __future__ import annotations

import json
from typing import Literal, Optional

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.base.especialista import construir_especialista
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas import repositorio as repo
from fabrica_agentica.mcp_servidores.cliente import ferramentas_de

CARTAO = CartaoAgente(
    nome="avaliador_auditor",
    titulo="Avaliador / Auditor",
    descricao="Confere, instrução por instrução, se a entrega respeita a demanda, os critérios de aceite, as normas e o processo da fábrica (Instruction Fidelity Auditing). Também é o juiz LLM dos datasets de avaliação.",
    skills=[
        Skill(id="auditar_fidelidade", nome="Auditar fidelidade", descricao="Relatório de cumprimento das instruções originais, com evidência, antes da autorização humana"),
        Skill(id="julgar_saida", nome="Julgar saída", descricao="Juiz LLM-as-judge para os datasets de avaliação (fase 6)"),
    ],
    secao_quadro="auditoria",
)

SISTEMA = """Você é o Auditor de fidelidade da AI Software Factory (NovaForja Software, empresa fictícia).
Antes de a entrega ser autorizada por uma pessoa, confira se ela respeita as instruções originais.

1. Liste as instruções da DEMANDA (o pedido do solicitante) e da ESPECIFICAÇÃO (cada critério de aceite e cada norma
   aplicável). Uma instrução por item, com a origem.
2. Para cada uma, procure a evidência no código da branch (diff_da_branch, ler_arquivo_workspace) e nos pareceres:
   cumprida (true), descumprida (false) ou sem evidência suficiente (null). Cite a evidência (arquivo, teste, parecer).
3. Consulte o manual quando precisar confirmar uma norma.
Seja literal: não dê como cumprida uma instrução sem evidência. Não altere nada."""


class InstrucaoAuditada(BaseModel):
    instrucao: str
    origem: Literal["demanda", "especificacao", "norma", "processo"]
    cumprida: Optional[bool] = Field(description="true, false, ou null se não há evidência suficiente")
    evidencia: str
    gravidade: Literal["critica", "importante", "menor"]


class RelatorioFidelidade(BaseModel):
    instrucoes: list[InstrucaoAuditada]
    resumo: str
    confianca: float = Field(description="Confiança no relatório, de 0 a 1")


def conferir_processo(estado: EstadoEspecialista) -> dict:
    """Instruções de processo da fábrica, conferidas sem LLM, e o veredito final de fidelidade."""
    tarefa = estado.get("tarefa") or {}
    entradas = tarefa.get("entradas") or {}
    relatorio = dict(estado.get("resultado") or {})
    instrucoes = list(relatorio.get("instrucoes") or [])
    codigo, consenso, pareceres = entradas.get("codigo") or {}, entradas.get("consenso") or {}, entradas.get("pareceres") or {}
    pasta = repo.pasta_da_tarefa(tarefa)

    def registrar(texto: str, ok: Optional[bool], evidencia: str, gravidade: str = "critica") -> None:
        instrucoes.append({"instrucao": texto, "origem": "processo", "cumprida": ok, "evidencia": evidencia, "gravidade": gravidade})

    if codigo:
        alterados = codigo.get("arquivos_alterados") or []
        registrar("Todo código passa por Revisor, QA e Segurança antes da entrega", set(pareceres) >= {"revisor", "qa", "seguranca"},
                  f"pareceres presentes: {sorted(pareceres)}")
        registrar("O consenso de qualidade aprova o código", consenso.get("decisao") == "aprovar",
                  f"consenso {consenso.get('decisao')} (placar {consenso.get('placar')})")
        registrar("A entrega é documentada (README, CHANGELOG, texto do PR)", bool((entradas.get("documentacao") or {}).get("commit")),
                  f"commit de documentação: {(entradas.get('documentacao') or {}).get('commit')}", "importante")
        registrar("Só arquivos da pasta do projeto são alterados", bool(pasta) and all(a.startswith(f"{pasta}/") for a in alterados),
                  f"{len(alterados)} arquivo(s); pasta {pasta}")
        registrar("O que o Gerador declarou ter alterado confere com o git", not codigo.get("declarados_sem_alteracao"),
                  f"declarados sem alteração: {codigo.get('declarados_sem_alteracao') or 'nenhum'}")
        ws = repo.caminho_workspace(tarefa.get("demanda_id", ""))
        branch = codigo.get("branch") or ""
        publicada = bool(branch) and repo.espelho().exists() and bool(repo._git("branch", "--list", branch, git_dir=repo.espelho()).strip())
        registrar("Nada é publicado antes da autorização humana", not publicada and (ws / ".git").exists(),
                  "a branch ainda não existe no remoto" if not publicada else f"a branch {branch} já foi publicada")
    criticas_descumpridas = [i for i in instrucoes if i.get("gravidade") == "critica" and i.get("cumprida") is False]
    sem_evidencia = [i for i in instrucoes if i.get("cumprida") is None]
    relatorio.update({
        "instrucoes": instrucoes,
        "fiel": not criticas_descumpridas,
        "criticas_descumpridas": len(criticas_descumpridas),
        "sem_evidencia": len(sem_evidencia),
        "cumpridas": sum(1 for i in instrucoes if i.get("cumprida") is True),
        "total": len(instrucoes),
    })
    return {"resultado": relatorio, "messages": [AIMessage(content=json.dumps(relatorio, ensure_ascii=False))]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, [repo.diff_da_branch, repo.ler_arquivo_workspace, *ferramentas_de(["buscar_manual_engenharia"])],
                                  RelatorioFidelidade, pos_entrega=conferir_processo)


grafo = construir().compile()


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("RelatorioFidelidade")
def _fidelidade_demo(texto: str) -> dict:
    return {"instrucoes": [{"instrucao": "Atender à demanda descrita pelo solicitante", "origem": "demanda", "cumprida": True,
                            "evidencia": "[modo demonstração] módulo e teste gerados", "gravidade": "critica"}],
            "resumo": "[modo demonstração] As instruções de processo são conferidas de forma determinística.", "confianca": 0.7}
