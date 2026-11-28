"""Acesso ao repositório sandbox (DriccoC/fabrica-agentica-sandbox) pelos agentes.

- ESPELHO: cópia bare local do sandbox (workspaces/_origem/...). Os agentes nunca usam credenciais do
  GitHub: leem e clonam deste espelho. Atualizar o espelho e publicar branches (push/PR) é papel do
  agente Entrega, com o token restrito ao sandbox e só depois da aprovação humana (fase 5).
- Leitura (Arquiteto e Gerador): `listar_arquivos_repositorio` e `ler_arquivo_repositorio` leem a main
  do espelho.
- Escrita (só o Gerador): cada demanda tem um workspace próprio (clone do espelho numa branch de
  trabalho). As ferramentas de escrita só alcançam arquivos dentro do workspace e fora de `.git/`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Annotated, Optional

from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from fabrica_agentica.config import RAIZ

RAIZ_WORKSPACES = Path(os.getenv("FABRICA_WORKSPACES", RAIZ / "workspaces"))
URL_SANDBOX = "https://github.com/DriccoC/fabrica-agentica-sandbox.git"
SEMENTE_SANDBOX = RAIZ / "dados" / "sandbox" / "fabrica-agentica-sandbox.bundle"  # git bundle da main do sandbox
PASTAS_DOS_PROJETOS = {"pagafacil": "pagafacil"}  # projeto -> pasta no sandbox (Portal e AppCampo ainda não têm código)
LIMITE_BYTES = 100_000
AUTOR_COMMIT = ("Gerador (AI Software Factory)", "gerador@ai-software-factory.local")


class AcessoNegado(PermissionError):
    pass


def espelho() -> Path:
    return Path(os.getenv("FABRICA_SANDBOX_ESPELHO", RAIZ_WORKSPACES / "_origem" / "fabrica-agentica-sandbox.git"))


def _git(*args: str, cwd: Optional[Path] = None, git_dir: Optional[Path] = None, env: Optional[dict] = None) -> str:
    comando = ["git", *(["--git-dir", str(git_dir)] if git_dir else []), *args]
    feito = subprocess.run(comando, cwd=cwd, capture_output=True, text=True, timeout=60, env=env)
    if feito.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} falhou: {feito.stderr.strip()[:400]}")
    return feito.stdout


def criar_espelho(origem: str = URL_SANDBOX) -> Path:
    """Cria ou atualiza o espelho local. Usa as credenciais git de quem roda (passo manual, fora dos agentes).

    O GITHUB_TOKEN do .env é o token dos agentes (restrito ao sandbox) e fica fora deste passo: o helper de
    credenciais do gh daria prioridade a ele. O sandbox no GitHub é privado: sem acesso a ele (professor, modo
    demonstração), o espelho é criado da semente versionada no projeto (`SEMENTE_SANDBOX`, a main do sandbox).
    """
    destino = espelho()
    env = {k: v for k, v in os.environ.items() if k not in {"GITHUB_TOKEN", "GH_TOKEN"}}
    if destino.exists():
        _git("fetch", "--prune", "origin", "+refs/heads/*:refs/heads/*", git_dir=destino, env=env)
        return destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        _git("clone", "--bare", origem, str(destino), env=env | {"GIT_TERMINAL_PROMPT": "0"})
    except RuntimeError:
        if origem != URL_SANDBOX or not SEMENTE_SANDBOX.exists():
            raise
        _git("clone", "--bare", str(SEMENTE_SANDBOX), str(destino), env=env)
    return destino


def criar_espelho_da_semente() -> Path:
    """Espelho a partir da semente versionada (sem rede e sem credenciais): o modo dos notebooks e da demonstração."""
    destino = espelho()
    if not destino.exists():
        destino.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "--bare", str(SEMENTE_SANDBOX), str(destino))
    return destino


def pasta_do_projeto(projeto: Optional[str]) -> Optional[str]:
    return PASTAS_DOS_PROJETOS.get((projeto or "").strip().lower().replace(" ", ""))


PALAVRAS_VAZIAS = {"quero", "queremos", "precisamos", "preciso", "para", "que", "com", "uma", "nos", "nas", "dos", "das",
                   "projeto", "pagafacil", "portal", "appcampo", "novo", "nova", "poder", "possa", "deve", "sistema", "como", "usuario"}


def slug(texto: str, palavras: int = 5) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    termos = [t for t in re.findall(r"[a-z0-9]+", sem_acento.lower()) if len(t) > 2 and t not in PALAVRAS_VAZIAS][:palavras]
    return "-".join(termos) or "demanda"


def nome_branch(demanda_id: str, texto: str) -> str:
    """MAN-02 §4: tipo/numero-descricao-curta. O número da história só existe depois do registro no
    backlog (Entrega), então usamos o identificador curto da demanda."""
    return f"feat/d{re.sub(r'[^0-9a-z]', '', demanda_id.lower())[:6]}-{slug(texto)}"


# ------------------------------------------------------------------------------- workspace
def caminho_workspace(demanda_id: str) -> Path:
    return RAIZ_WORKSPACES / re.sub(r"[^0-9A-Za-z_-]", "_", demanda_id)


def preparar_workspace(demanda_id: str, branch: str) -> Path:
    ws = caminho_workspace(demanda_id)
    if not (ws / ".git").exists():
        if not espelho().exists():
            raise RuntimeError(f"Espelho do sandbox não encontrado em {espelho()}. Rode scripts/sincronizar_sandbox.py.")
        _git("clone", "-q", str(espelho()), str(ws))
    existentes = _git("branch", "--list", branch, cwd=ws).strip()
    _git("checkout", "-q", branch, cwd=ws) if existentes else _git("checkout", "-q", "-b", branch, cwd=ws)
    return ws


def resolver(ws: Path, relativo: str) -> Path:
    alvo = (ws / relativo).resolve()
    if ws.resolve() not in alvo.parents and alvo != ws.resolve():
        raise AcessoNegado(f"Caminho fora do workspace: {relativo}")
    if ".git" in alvo.relative_to(ws.resolve()).parts:
        raise AcessoNegado("O diretório .git não pode ser lido nem alterado pelos agentes.")
    return alvo


def commitar(ws: Path, mensagem: str, autor: tuple[str, str] = AUTOR_COMMIT) -> Optional[str]:
    _git("add", "-A", cwd=ws)
    if not _git("status", "--porcelain", cwd=ws).strip():
        return None
    nome, email = autor
    _git("-c", f"user.name={nome}", "-c", f"user.email={email}", "commit", "-q", "-m", mensagem, cwd=ws)
    return _git("rev-parse", "--short", "HEAD", cwd=ws).strip()


def diff(ws: Path, base: str = "origin/main", limite: int = 12_000) -> dict:
    estatistica = _git("diff", "--stat", f"{base}...HEAD", cwd=ws).strip()
    patch = _git("diff", f"{base}...HEAD", cwd=ws)
    arquivos = [l for l in _git("diff", "--name-only", f"{base}...HEAD", cwd=ws).splitlines() if l]
    return {"arquivos": arquivos, "estatistica": estatistica, "patch": patch[:limite], "patch_truncado": len(patch) > limite}


def _workspace_da_tarefa(tarefa: dict) -> Path:
    demanda_id = (tarefa or {}).get("demanda_id")
    if not demanda_id:
        raise AcessoNegado("Tarefa sem demanda_id: o workspace não pode ser localizado.")
    ws = caminho_workspace(demanda_id)
    if not (ws / ".git").exists():
        raise AcessoNegado("Workspace da demanda ainda não foi preparado.")
    return ws


def pasta_da_tarefa(tarefa: dict) -> Optional[str]:
    entradas = (tarefa or {}).get("entradas") or {}
    projeto = (entradas.get("especificacao") or {}).get("projeto") or (entradas.get("demanda") or {}).get("projeto")
    pasta = pasta_do_projeto(projeto)
    if pasta:
        return pasta
    # fallback: a pasta dos arquivos que a branch alterou, se for de um projeto conhecido
    alterados = (entradas.get("codigo") or {}).get("arquivos_alterados") or []
    candidatas = {a.split("/", 1)[0] for a in alterados if "/" in a} & set(PASTAS_DOS_PROJETOS.values())
    return candidatas.pop() if len(candidatas) == 1 else None


def lint(ws: Path, pasta: str) -> list[dict]:
    """Roda o ruff na pasta do projeto (com a configuração do próprio projeto) e devolve os erros."""
    alvo = ws / pasta
    feito = subprocess.run([sys.executable, "-m", "ruff", "check", "--output-format", "json", "--no-cache", "."],
                           cwd=alvo, capture_output=True, text=True, timeout=120)
    try:
        erros = json.loads(feito.stdout or "[]")
    except ValueError:
        return [{"arquivo": pasta, "linha": None, "codigo": "ruff", "mensagem": feito.stderr.strip()[:300]}]
    return [{"arquivo": f"{pasta}/{Path(e['filename']).resolve().relative_to(alvo.resolve())}", "linha": (e.get("location") or {}).get("row"),
             "codigo": e.get("code"), "mensagem": e.get("message")} for e in erros]


# ------------------------------------------------------------------------------- ferramentas de leitura (main do espelho)
@tool
def listar_arquivos_repositorio(pasta: str = "") -> str:
    """Lista os arquivos versionados na main do repositório sandbox (opcionalmente só de uma pasta, ex.: 'pagafacil')."""
    arquivos = _git("ls-tree", "-r", "--name-only", "main", git_dir=espelho()).splitlines()
    return "\n".join(a for a in arquivos if a.startswith(pasta.strip("/"))) or "(nenhum arquivo)"


@tool
def ler_arquivo_repositorio(caminho: str) -> str:
    """Lê um arquivo da main do repositório sandbox (caminho relativo à raiz, ex.: 'pagafacil/app/main.py')."""
    if ".." in Path(caminho).parts or caminho.startswith((".git", "/")):
        return "Acesso negado: caminho inválido."
    try:
        return _git("show", f"main:{caminho}", git_dir=espelho())[:LIMITE_BYTES]
    except RuntimeError as erro:
        return f"Erro: {erro}"


# ------------------------------------------------------------------------------- ferramentas do workspace (Gerador)
@tool
def listar_arquivos_workspace(tarefa: Annotated[dict, InjectedState("tarefa")], pasta: str = "") -> str:
    """Lista os arquivos do workspace da demanda (a branch de trabalho do Gerador)."""
    ws = _workspace_da_tarefa(tarefa)
    arquivos = _git("ls-files", "--cached", "--others", "--exclude-standard", cwd=ws).splitlines()
    return "\n".join(a for a in arquivos if a.startswith(pasta.strip("/"))) or "(nenhum arquivo)"


@tool
def ler_arquivo_workspace(caminho: str, tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Lê um arquivo do workspace da demanda (caminho relativo à raiz do repositório)."""
    try:
        alvo = resolver(_workspace_da_tarefa(tarefa), caminho)
    except AcessoNegado as erro:
        return f"Acesso negado: {erro}"
    return alvo.read_text(encoding="utf-8")[:LIMITE_BYTES] if alvo.is_file() else f"Arquivo não existe: {caminho}"


@tool
def escrever_arquivo_workspace(caminho: str, conteudo: str, tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Cria ou substitui por inteiro um arquivo do workspace da demanda. Use para arquivos novos ou reescritas completas."""
    try:
        alvo = resolver(_workspace_da_tarefa(tarefa), caminho)
    except AcessoNegado as erro:
        return f"Acesso negado: {erro}"
    if len(conteudo.encode()) > LIMITE_BYTES:
        return "Recusado: arquivo maior que o limite de 100 KB."
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_text(conteudo, encoding="utf-8")
    return f"Gravado: {caminho} ({len(conteudo.splitlines())} linhas)"


@tool
def substituir_trecho_workspace(caminho: str, trecho_atual: str, trecho_novo: str, tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Substitui um trecho exato (que aparece uma única vez) num arquivo do workspace. Use para edições pontuais."""
    try:
        alvo = resolver(_workspace_da_tarefa(tarefa), caminho)
    except AcessoNegado as erro:
        return f"Acesso negado: {erro}"
    if not alvo.is_file():
        return f"Arquivo não existe: {caminho}"
    texto = alvo.read_text(encoding="utf-8")
    ocorrencias = texto.count(trecho_atual)
    if ocorrencias != 1:
        return f"Recusado: o trecho aparece {ocorrencias} vezes; ele precisa aparecer exatamente uma vez."
    alvo.write_text(texto.replace(trecho_atual, trecho_novo), encoding="utf-8")
    return f"Alterado: {caminho}"


@tool
def diff_da_branch(tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Mostra o que a branch de trabalho da demanda mudou em relação à main (estatística e patch)."""
    d = diff(_workspace_da_tarefa(tarefa))
    return json.dumps({"arquivos": d["arquivos"], "estatistica": d["estatistica"], "patch": d["patch"], "patch_truncado": d["patch_truncado"]}, ensure_ascii=False)


@tool
def analisar_lint_workspace(tarefa: Annotated[dict, InjectedState("tarefa")]) -> str:
    """Roda o ruff (análise estática exigida pelo MAN-02) na pasta do projeto da demanda e lista os erros."""
    pasta = pasta_da_tarefa(tarefa)
    if not pasta:
        return "Projeto sem repositório no sandbox."
    erros = lint(_workspace_da_tarefa(tarefa), pasta)
    return json.dumps({"erros": len(erros), "detalhes": erros[:40]}, ensure_ascii=False)


FERRAMENTAS_LEITURA = [listar_arquivos_repositorio, ler_arquivo_repositorio]
FERRAMENTAS_REVISAO = [diff_da_branch, listar_arquivos_workspace, ler_arquivo_workspace, analisar_lint_workspace]
FERRAMENTAS_WORKSPACE = [listar_arquivos_workspace, ler_arquivo_workspace, escrever_arquivo_workspace, substituir_trecho_workspace]
