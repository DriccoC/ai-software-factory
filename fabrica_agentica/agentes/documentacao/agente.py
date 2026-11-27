"""Agente Documentação: README, changelog e descrição do pull request, depois do consenso de qualidade.

Atua só com o código aprovado (não se documenta o que ainda pode ser rejeitado) e só escreve arquivos Markdown
na branch. O commit dos documentos é feito por `commitar_documentacao`, com autoria própria.
"""

from __future__ import annotations

import json
from datetime import date

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.base.especialista import construir_especialista
from fabrica_agentica.config import modo_demo
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas import repositorio as repo
from fabrica_agentica.ferramentas.qualidade import FERRAMENTAS_DOCUMENTACAO
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="documentacao",
    titulo="Documentação",
    descricao="Depois da aprovação do código, atualiza README e changelog do serviço (só arquivos .md) e escreve o título e a descrição do pull request.",
    skills=[Skill(id="documentar_entrega", nome="Documentar entrega", descricao="README, CHANGELOG e texto do pull request")],
    secao_quadro="documentacao",
    papel_modelo="auxiliar",
)

SISTEMA = """Você é o agente Documentação da AI Software Factory (NovaForja Software, empresa fictícia).
O código da branch já foi aprovado. Documente a entrega:
1. Leia o diff (diff_da_branch) e o README do serviço.
2. Atualize o README do serviço com as rotas ou o comportamento novos e acrescente uma entrada no CHANGELOG.md do
   serviço (crie se não existir), usando escrever_documentacao_workspace. Só arquivos .md.
3. Escreva o título do pull request no padrão Conventional Commits e uma descrição com: o que muda, por quê
   (demanda e histórias), como testar, decisões e pendências. Cite a decisão de arquitetura (ADR).
Não altere código."""


class DocumentacaoEntrega(BaseModel):
    titulo_pr: str = Field(description="Título do PR no padrão Conventional Commits")
    descricao_pr: str = Field(description="Descrição do PR em Markdown")
    changelog: list[str]
    arquivos_atualizados: list[str]


def _demanda(estado: EstadoEspecialista) -> tuple[str, dict]:
    tarefa = estado.get("tarefa") or {}
    return tarefa.get("demanda_id", ""), (tarefa.get("entradas") or {})


def preparar(estado: EstadoEspecialista) -> dict:
    demanda_id, entradas = _demanda(estado)
    if modo_demo():  # documentação roteirizada para o fluxo rodar sem LLM
        pasta = repo.pasta_da_tarefa(estado.get("tarefa") or {})
        ws = repo.caminho_workspace(demanda_id)
        if pasta and (ws / ".git").exists():
            changelog = ws / pasta / "CHANGELOG.md"
            anterior = changelog.read_text(encoding="utf-8") if changelog.exists() else "# Changelog\n"
            texto = (entradas.get("demanda") or {}).get("texto", "")
            changelog.write_text(f"{anterior}\n## {date.today().isoformat()}\n- {texto} (demanda {demanda_id})\n", encoding="utf-8")
    return {}


def commitar_documentacao(estado: EstadoEspecialista) -> dict:
    demanda_id, _ = _demanda(estado)
    ws = repo.caminho_workspace(demanda_id)
    resultado = dict(estado.get("resultado") or {})
    commit = repo.commitar(ws, f"docs: {resultado.get('titulo_pr', 'documentação da entrega')[:60]}",
                           autor=("Documentação (AI Software Factory)", "documentacao@ai-software-factory.local")) if (ws / ".git").exists() else None
    alterados = repo._git("show", "--name-only", "--format=", commit, cwd=ws).split() if commit else []
    resultado.update({"commit": commit, "arquivos_atualizados": alterados})
    return {"resultado": resultado, "messages": [AIMessage(content=json.dumps(resultado, ensure_ascii=False))]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, FERRAMENTAS_DOCUMENTACAO, DocumentacaoEntrega,
                                  nos_preparo=[("preparar", preparar)], pos_entrega=commitar_documentacao)


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("DocumentacaoEntrega")
def _documentacao_demo(texto: str) -> dict:
    return {"titulo_pr": "feat: entrega da demanda (modo demonstração)", "descricao_pr": "## O que muda\n[modo demonstração]",
            "changelog": ["Entrada roteirizada"], "arquivos_atualizados": []}
