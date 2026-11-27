"""Publica no Agent Server o nome, a descrição e as skills de cada agente (Agent Card A2A).

O Agent Card nativo usa o nome e a descrição do assistant e gera uma skill única; as skills da fábrica
ficam em `metadata.fabrica` do assistant, que o registro do supervisor lê. As tags de tracing de cada agente vêm do
próprio grafo publicado (observabilidade/rastreio.py: para_servidor), não da configuração do assistant. Rode com o servidor de pé:

    .venv/bin/python scripts/registrar_agentes.py          # padrão: http://127.0.0.1:2024
    FABRICA_SERVIDORES=http://127.0.0.1:2024,http://127.0.0.1:2025 .venv/bin/python scripts/registrar_agentes.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fabrica_agentica.a2a.transporte import COORDENADORES, ESPECIALISTAS, modulo_do_agente  # noqa: E402
from fabrica_agentica.agentes.tech_lead.supervisor import CARTAO as CARTAO_TECH_LEAD  # noqa: E402

SERVIDORES = [u.strip().rstrip("/") for u in os.getenv("FABRICA_SERVIDORES", os.getenv("FABRICA_A2A_URL", "http://127.0.0.1:2024")).split(",") if u.strip()]


def localizar(grafo: str) -> tuple[str, str] | None:
    for base in SERVIDORES:
        resposta = httpx.post(f"{base}/assistants/search", json={"graph_id": grafo, "limit": 5}, timeout=30)
        if resposta.status_code == 404:  # o grafo não existe neste servidor
            continue
        achados = resposta.raise_for_status().json()
        if achados:
            return base, achados[0]["assistant_id"]
    print(f"Aviso: o grafo {grafo!r} não está em nenhum servidor ({', '.join(SERVIDORES)}); seguindo com os demais.", file=sys.stderr)
    return None


def main() -> list[dict]:
    cartoes = [CARTAO_TECH_LEAD, *(modulo_do_agente(n).CARTAO for n in [*ESPECIALISTAS, *COORDENADORES])]
    publicados = []
    for cartao in cartoes:
        achado = localizar(cartao.nome)
        if achado is None:
            continue
        BASE, assistant_id = achado
        httpx.patch(f"{BASE}/assistants/{assistant_id}", json={"name": cartao.titulo, "description": cartao.descricao,
                                                             "metadata": cartao.metadata_a2a()}, timeout=30).raise_for_status()
        card = httpx.get(f"{BASE}/.well-known/agent-card.json", params={"assistant_id": assistant_id}, timeout=30).raise_for_status().json()
        publicados.append({"grafo": cartao.nome, "assistant_id": assistant_id, "nome": card["name"], "url": card["url"],
                           "streaming": card["capabilities"]["streaming"], "skills_fabrica": [s.id for s in cartao.skills]})
    print(json.dumps(publicados, ensure_ascii=False, indent=2))
    return publicados


if __name__ == "__main__":
    main()
