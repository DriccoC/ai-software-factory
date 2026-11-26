"""Execução isolada dos testes do código gerado (usada pelo agente QA).

Modo docker (padrão quando o Docker responde):
1. instalação: as dependências declaradas no pyproject do serviço são instaladas num volume (`pip --target`),
   num container com rede, só para isso;
2. execução: os testes rodam num container python:3.12-slim SEM rede, com limite de memória, CPU, processos e
   tempo, código montado só para leitura e sem escrita de bytecode.

Modo local (sem Docker, ex.: avaliação do professor e testes automatizados): roda o pytest num subprocesso com
timeout, com o mesmo relatório e o campo `isolamento` dizendo que não houve container.

Escolha por FABRICA_SANDBOX=docker|local (padrão: docker se disponível).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Optional

from fabrica_agentica.config import RAIZ

IMAGEM = os.getenv("FABRICA_SANDBOX_IMAGEM", "python:3.12-slim")
CACHE_DEPENDENCIAS = Path(os.getenv("FABRICA_SANDBOX_CACHE", RAIZ / "workspaces" / "_deps"))
TIMEOUT_TESTES = int(os.getenv("FABRICA_SANDBOX_TIMEOUT", "120"))


def docker_disponivel() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, timeout=20).returncode == 0


def modo() -> str:
    escolhido = os.getenv("FABRICA_SANDBOX", "").strip().lower()
    if escolhido in {"docker", "local"}:
        return escolhido
    return "docker" if docker_disponivel() else "local"


def dependencias(pasta_projeto: Path) -> list[str]:
    arquivo = pasta_projeto / "pyproject.toml"
    if not arquivo.exists():
        return ["pytest>=8"]
    dados = tomllib.loads(arquivo.read_text(encoding="utf-8")).get("project", {})
    extras = dados.get("optional-dependencies", {})
    return sorted({*dados.get("dependencies", []), *extras.get("teste", []), *extras.get("test", []), "pytest>=8"})


def _resumo_pytest(saida: str, codigo: int, isolamento: str, tempo_esgotado: bool = False) -> dict:
    numero = lambda padrao: int((re.search(padrao, saida) or [0, 0])[1])  # noqa: E731
    falhas = re.findall(r"^(?:FAILED|ERROR) (\S+)(?: - (.*))?$", saida, re.M)
    return {
        "executou": not tempo_esgotado and ("passed" in saida or "failed" in saida or "error" in saida or "no tests ran" in saida),
        "passaram": numero(r"(\d+) passed"),
        "falharam": numero(r"(\d+) failed") + numero(r"(\d+) errors?"),
        "falhas": [{"teste": t, "erro": (e or "")[:300]} for t, e in falhas][:30],
        "codigo_saida": codigo,
        "tempo_esgotado": tempo_esgotado,
        "isolamento": isolamento,
        "saida": saida[-4000:],
    }


def _volume_dependencias(deps: list[str]) -> Path:
    chave = hashlib.sha256("\n".join(deps).encode()).hexdigest()[:16]
    destino = CACHE_DEPENDENCIAS / chave
    if not (destino / ".pronto").exists():
        destino.mkdir(parents=True, exist_ok=True)
        feito = subprocess.run(["docker", "run", "--rm", "-v", f"{destino}:/deps", IMAGEM, "pip", "install", "--quiet",
                                "--disable-pip-version-check", "--target", "/deps", *deps], capture_output=True, text=True, timeout=600)
        if feito.returncode != 0:
            raise RuntimeError(f"Falha ao instalar dependências no sandbox: {feito.stderr[-600:]}")
        (destino / ".pronto").write_text("ok", encoding="utf-8")
    return destino


def executar_testes(pasta_projeto: Path, testes_extras: Optional[Path] = None, timeout: int = TIMEOUT_TESTES) -> dict:
    """Roda a suíte do serviço (e, se houver, os testes extras do QA) e devolve o resumo do pytest."""
    pasta_projeto = pasta_projeto.resolve()
    alvos = ["tests"] + (["/qa"] if testes_extras and any(testes_extras.glob("test_*.py")) else [])
    if modo() == "local":
        alvos_locais = ["tests"] + ([str(testes_extras.resolve())] if "/qa" in alvos else [])
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"} | {"PYTHONPATH": str(pasta_projeto), "PYTHONDONTWRITEBYTECODE": "1"}
        deps = dependencias(pasta_projeto)
        if shutil.which("uv") and deps != ["pytest>=8"]:
            # ambiente efêmero com as dependências do serviço (o código não é instalado: PYTHONPATH aponta para ele)
            interprete = ["uv", "run", "-q", "--no-project", "--python", "3.12", *[x for d in deps for x in ("--with", d)], "python"]
        else:
            interprete = [sys.executable]
        try:
            feito = subprocess.run([*interprete, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", *alvos_locais],
                                   cwd=pasta_projeto, capture_output=True, text=True, timeout=timeout, env=env)
        except subprocess.TimeoutExpired as erro:
            return _resumo_pytest(str(erro.stdout or ""), -1, "processo local (sem Docker)", tempo_esgotado=True)
        return _resumo_pytest(feito.stdout + feito.stderr, feito.returncode, "processo local (sem Docker)")

    deps = _volume_dependencias(dependencias(pasta_projeto))
    nome = f"fabrica-qa-{hashlib.sha1(str(pasta_projeto).encode()).hexdigest()[:10]}"
    comando = ["docker", "run", "--rm", "--name", nome, "--network", "none", "--memory", "1g", "--cpus", "1", "--pids-limit", "256",
               "--read-only", "--tmpfs", "/tmp", "-e", "PYTHONPATH=/deps:/app", "-e", "PYTHONDONTWRITEBYTECODE=1",
               "-v", f"{pasta_projeto}:/app:ro", "-v", f"{deps}:/deps:ro"]
    if "/qa" in alvos:
        comando += ["-v", f"{testes_extras.resolve()}:/qa:ro"]
    comando += ["-w", "/app", IMAGEM, "python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "--rootdir", "/app", *alvos]
    try:
        feito = subprocess.run(comando, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as erro:
        subprocess.run(["docker", "kill", nome], capture_output=True)
        return _resumo_pytest(str(erro.stdout or ""), -1, "docker sem rede (tempo esgotado)", tempo_esgotado=True)
    return _resumo_pytest(feito.stdout + feito.stderr, feito.returncode, "docker sem rede, 1 GB, 1 CPU, só leitura")
