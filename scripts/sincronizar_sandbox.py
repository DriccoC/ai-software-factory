"""Cria ou atualiza o espelho local do repositório sandbox (workspaces/_origem/).

Os agentes leem e clonam deste espelho e nunca usam credenciais do GitHub. Este passo é manual e usa
as credenciais git de quem o executa.

    .venv/bin/python scripts/sincronizar_sandbox.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fabrica_agentica.ferramentas.repositorio import _git, criar_espelho  # noqa: E402

if __name__ == "__main__":
    destino = criar_espelho()
    ultimo = _git("log", "--oneline", "-1", "main", git_dir=destino).strip()
    print(f"Espelho em {destino}\nmain: {ultimo}")
