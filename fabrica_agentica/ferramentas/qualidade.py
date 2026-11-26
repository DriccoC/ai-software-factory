"""Ferramentas dos agentes de qualidade (QA, Segurança e Documentação) sobre o workspace da demanda.

- QA: escreve testes extras numa pasta PRIVADA (workspaces/<demanda>__qa), fora da branch (o Gerador é o único
  que escreve código na branch), e executa a suíte do serviço junto com esses testes no sandbox.
- Segurança: SAST com bandit, busca de segredos nas linhas acrescentadas pela branch e checagem das dependências
  declaradas no pyproject contra a base OSV (com a regra de CVSS do MAN-04).
- Documentação: só escreve arquivos Markdown na branch.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from fabrica_agentica.ferramentas import apis, hardcoded
from fabrica_agentica.ferramentas import repositorio as repo
from fabrica_agentica.sandbox import executor

PADROES_SEGREDO = {
    "chave_aws": r"AKIA[0-9A-Z]{16}",
    "token_github": r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}",
    "chave_anthropic": r"sk-ant-[A-Za-z0-9_-]{20,}",
    "chave_openai": r"sk-[A-Za-z0-9]{32,}",
    "chave_privada": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "senha_literal": r"(?i)(password|senha|secret|token|api_key)\s*[:=]\s*['\"][^'\"\s]{8,}['\"]",
}


def pasta_qa(demanda_id: str) -> Path:
    return repo.RAIZ_WORKSPACES / f"{repo.caminho_workspace(demanda_id).name}__qa"


def _alvo(tarefa: dict) -> tuple[Path, str]:
    ws = repo._workspace_da_tarefa(tarefa)
    pasta = repo.pasta_da_tarefa(tarefa)
    if not pasta:
        raise repo.AcessoNegado("Projeto sem repositório no sandbox.")
    return ws, pasta


# ------------------------------------------------------------------------------- QA
def rodar_testes(tarefa: dict) -> dict:
    ws, pasta = _alvo(tarefa)
    extras = pasta_qa(tarefa["demanda_id"])
    return executor.executar_testes(ws / pasta, extras if extras.exists() else None)


@tool
def escrever_teste_qa(nome_arquivo: str, conteudo: str, tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Grava um arquivo de teste do QA (ex.: 'test_qa_estorno.py') na pasta privada do QA, fora da branch. Os testes
    importam o serviço como `from app... import ...` e rodam junto com a suíte do projeto."""
    if not re.fullmatch(r"test_[a-z0-9_]+\.py", nome_arquivo):
        return "Recusado: use um nome no formato test_<algo>.py, sem pastas."
    destino = pasta_qa(tarefa["demanda_id"])
    destino.mkdir(parents=True, exist_ok=True)
    (destino / nome_arquivo).write_text(conteudo, encoding="utf-8")
    return f"Gravado na pasta do QA: {nome_arquivo}"


@tool
def executar_testes_sandbox(tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Executa a suíte de testes do serviço (e os testes do QA) no sandbox isolado e devolve passou/falhou com os erros."""
    r = rodar_testes(tarefa)
    return json.dumps({k: r[k] for k in ("executou", "passaram", "falharam", "falhas", "tempo_esgotado", "isolamento")} | {"saida": r["saida"][-2500:]}, ensure_ascii=False)


# ------------------------------------------------------------------------------- Segurança
def sast(ws: Path, pasta: str) -> list[dict]:
    feito = subprocess.run([sys.executable, "-m", "bandit", "-q", "-r", "app", "-f", "json"], cwd=ws / pasta, capture_output=True, text=True, timeout=120)
    try:
        dados = json.loads(feito.stdout or "{}")
    except ValueError:
        return []
    return [{"arquivo": f"{pasta}/{r['filename']}", "linha": r.get("line_number"), "regra": f"bandit {r.get('test_id')}",
             "severidade_bandit": r.get("issue_severity"), "confianca_bandit": r.get("issue_confidence"), "descricao": r.get("issue_text")}
            for r in dados.get("results", [])]


def segredos(ws: Path) -> list[dict]:
    """Procura segredos nas linhas ACRESCENTADAS pela branch (não no histórico inteiro)."""
    achados, arquivo = [], None
    for linha in repo._git("diff", "origin/main...HEAD", "--unified=0", cwd=ws).splitlines():
        if linha.startswith("+++ "):
            arquivo = linha[6:] if linha.startswith("+++ b/") else linha[4:]
        elif linha.startswith("+") and not linha.startswith("+++"):
            for nome, padrao in PADROES_SEGREDO.items():
                if re.search(padrao, linha):
                    achados.append({"arquivo": arquivo, "tipo": nome, "trecho": linha[1:80].strip()})
    return achados


def dependencias_vulneraveis(ws: Path, pasta: str) -> list[dict]:
    arquivo = ws / pasta / "pyproject.toml"
    if not arquivo.exists():
        return []
    declaradas = tomllib.loads(arquivo.read_text(encoding="utf-8")).get("project", {}).get("dependencies", [])
    resultado = []
    for dep in declaradas:
        m = re.match(r"\s*([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?\s*(?:>=|==|~=)\s*([0-9][0-9A-Za-z.]*)", dep)
        if not m:
            resultado.append({"dependencia": dep, "verificado": False, "motivo": "sem versão mínima declarada"})
            continue
        pacote, versao = m.group(1).lower(), m.group(2)
        try:
            dados = apis.consultar_vulnerabilidades(pacote, versao)
            maior = max((v.get("cvss") or 0 for v in dados.get("vulnerabilidades", [])), default=0)
            resultado.append({"dependencia": dep, "pacote": pacote, "versao_minima": versao, "verificado": True,
                              "vulnerabilidades": len(dados.get("vulnerabilidades", [])), "maior_cvss": maior,
                              "classificacao": hardcoded.classificar_cvss(maior) if maior else None})
        except apis.ErroAPIExterna as erro:
            resultado.append({"dependencia": dep, "pacote": pacote, "verificado": False, "motivo": str(erro)[:200]})
    return resultado


@tool
def analisar_sast_workspace(tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Roda o bandit (análise estática de segurança) no código do serviço e lista os achados."""
    ws, pasta = _alvo(tarefa)
    return json.dumps(sast(ws, pasta)[:40], ensure_ascii=False)


@tool
def procurar_segredos_workspace(tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Procura chaves, tokens e senhas literais nas linhas acrescentadas pela branch da demanda."""
    ws, _ = _alvo(tarefa)
    return json.dumps(segredos(ws), ensure_ascii=False)


@tool
def verificar_dependencias_workspace(tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Confere as dependências declaradas no pyproject do serviço contra a base OSV (CVSS e regra do MAN-04)."""
    ws, pasta = _alvo(tarefa)
    return json.dumps(dependencias_vulneraveis(ws, pasta), ensure_ascii=False)


# ------------------------------------------------------------------------------- Documentação
@tool
def escrever_documentacao_workspace(caminho: str, conteudo: str, tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Cria ou substitui um arquivo Markdown (.md) na branch da demanda, ex.: 'pagafacil/README.md' ou 'pagafacil/CHANGELOG.md'."""
    if not caminho.endswith(".md"):
        return "Recusado: a Documentação só escreve arquivos .md."
    try:
        alvo = repo.resolver(repo._workspace_da_tarefa(tarefa), caminho)
    except repo.AcessoNegado as erro:
        return f"Acesso negado: {erro}"
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_text(conteudo, encoding="utf-8")
    return f"Gravado: {caminho}"


FERRAMENTAS_QA = [repo.diff_da_branch, repo.ler_arquivo_workspace, repo.listar_arquivos_workspace, escrever_teste_qa, executar_testes_sandbox]
FERRAMENTAS_SEGURANCA = [repo.diff_da_branch, repo.ler_arquivo_workspace, analisar_sast_workspace, procurar_segredos_workspace, verificar_dependencias_workspace]
FERRAMENTAS_DOCUMENTACAO = [repo.diff_da_branch, repo.ler_arquivo_workspace, repo.listar_arquivos_workspace, escrever_documentacao_workspace]
