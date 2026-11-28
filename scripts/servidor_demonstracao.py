"""Agent Server dos especialistas em modo demonstração: sem chaves, sem .env e sem tocar em `dados/` (F8.1).

É o servidor que o notebook 08 usa para a troca A2A ao vivo (Agent Card, `message/send`, `input-required` e
retomada). Difere de `servidores/especialistas` em três pontos:

- a configuração (`servidores/demonstracao/langgraph.json`) não carrega o `.env`: nenhuma chave entra no processo e
  o tracing do LangSmith fica desligado;
- o provedor é o modelo roteirizado (`LLM_PROVIDER=demo`) e as APIs usam respostas gravadas;
- Store, workspaces e espelho do sandbox ficam numa pasta temporária (o espelho é criado da semente versionada).

    .venv/bin/python scripts/servidor_demonstracao.py            # porta 2024
    .venv/bin/python scripts/servidor_demonstracao.py --porta 2124
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--porta", type=int, default=2024)
    args = parser.parse_args()
    pasta = Path(tempfile.mkdtemp(prefix="fabrica-servidor-demo-"))
    os.environ.update({
        "LLM_PROVIDER": "demo", "APIS_OFFLINE": "1", "LANGSMITH_TRACING": "false", "GITHUB_ESCRITA_REAL": "0",
        "RAG_BACKEND": "faiss", "FABRICA_FERRAMENTAS": "direto", "FABRICA_SANDBOX": "local",
        "FABRICA_STORE": str(pasta / "store.db"), "FABRICA_WORKSPACES": str(pasta / "workspaces"),
        "FABRICA_SANDBOX_ESPELHO": str(pasta / "workspaces" / "_origem" / "fabrica-agentica-sandbox.git"),
        "TQDM_DISABLE": "1",
    })
    sys.path.insert(0, str(RAIZ))
    from fabrica_agentica.ferramentas.repositorio import criar_espelho_da_semente

    criar_espelho_da_semente()
    print(f"Agent Server de demonstração em http://127.0.0.1:{args.porta} (dados em {pasta})", flush=True)
    langgraph = Path(sys.executable).parent / "langgraph"
    os.chdir(RAIZ / "servidores" / "demonstracao")
    os.execv(str(langgraph), [str(langgraph), "dev", "--no-browser", "--no-reload", "--port", str(args.porta)])


if __name__ == "__main__":
    main()
