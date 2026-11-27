"""Monitoramento em produção com tracing (F6.8): uma demanda no Agent Server e os traces dela no LangSmith.

Envia a demanda ao supervisor em produção (:2025, que delega por A2A aos especialistas em :2024), espera o fim ou a
primeira pausa humana (sem aprovar nada), e localiza no LangSmith:
- o trace do supervisor (metadado thread_id = thread da conversa no Agent Server);
- os traces dos especialistas acionados (thread_id = contextId do A2A, derivado da demanda).
Cada execução é registrada com um rótulo ("antes", "depois") em relatorio/etapa2/fase6_monitoramento.json, com os links
dos traces, o que a triagem viu e decidiu, a trajetória, o tempo e os tokens.

    .venv/bin/python scripts/monitorar_producao.py --rotulo antes --demanda "No Portal, quero que o cliente possa pagar a fatura por Pix."
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv  # noqa: E402
from langgraph_sdk import get_sync_client  # noqa: E402

load_dotenv(RAIZ / ".env")
SUP = os.getenv("FABRICA_SUPERVISOR_URL", "http://127.0.0.1:2025")
ESP = os.getenv("FABRICA_A2A_URL", "http://127.0.0.1:2024")
PROJETO = os.getenv("LANGSMITH_PROJECT", "ai-software-factory")
DESTINO = RAIZ / "relatorio" / "etapa2" / "fase6_monitoramento.json"


def traces_da_thread(client, thread_id: str, tentativas: int = 12) -> list:
    filtro = f'and(eq(metadata_key, "thread_id"), eq(metadata_value, "{thread_id}"))'
    for _ in range(tentativas):  # o LangSmith indexa o trace alguns segundos depois do fim do run
        raizes = list(client.list_runs(project_name=PROJETO, is_root=True, filter=filtro, limit=10))
        if raizes:
            return sorted(raizes, key=lambda r: r.start_time)
        time.sleep(5)
    return []


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demanda", required=True)
    parser.add_argument("--rotulo", required=True)
    parser.add_argument("--nota", default="")
    args = parser.parse_args()

    from langsmith import Client

    from fabrica_agentica.observabilidade.rastreio import contextos_da_demanda

    sup = get_sync_client(url=SUP)
    tech_lead = sup.assistants.search(graph_id="tech_lead", limit=1)[0]["assistant_id"]
    thread = sup.threads.create(metadata={"monitoramento": args.rotulo})
    inicio = time.perf_counter()
    run = sup.runs.wait(thread["thread_id"], tech_lead, input={"messages": [{"role": "user", "content": args.demanda}]},
                        metadata={"monitoramento": args.rotulo}, raise_error=False)
    duracao = round(time.perf_counter() - inicio, 1)
    estado = sup.threads.get_state(thread["thread_id"])
    valores = estado.get("values") or {}
    quadro = valores.get("quadro") or {}
    interrupcoes = [i for t in estado.get("tasks") or [] for i in t.get("interrupts") or []]
    rotas = [r for r in valores.get("rotas") or [] if r.get("demanda_id") == valores.get("demanda_id")]

    client = Client()
    raizes = traces_da_thread(client, thread["thread_id"])
    especialistas = {}
    for agente, context_id in contextos_da_demanda(valores.get("demanda_id") or "").items():
        achados = list(client.list_runs(project_name=PROJETO, is_root=True, limit=3,
                                        filter=f'and(eq(metadata_key, "thread_id"), eq(metadata_value, "{context_id}"))'))
        if achados:
            especialistas[agente] = {"context_id": context_id, "traces": [client.get_run_url(run=r, project_name=PROJETO) for r in achados],
                                     "tags": achados[0].tags}
    supervisor = raizes[-1] if raizes else None
    registro = {
        "rotulo": args.rotulo, "nota": args.nota, "quando": datetime.now().strftime("%Y-%m-%d %H:%M"), "demanda": args.demanda,
        "thread_id": thread["thread_id"], "demanda_id": valores.get("demanda_id"), "duracao_s": duracao,
        "status": (valores.get("saida") or {}).get("status") or ("pausa: " + str(interrupcoes[0]["value"].get("tipo")) if interrupcoes else None),
        "triagem": {k: (quadro.get("triagem") or {}).get(k) for k in ("duplicada", "relacionados", "justificativa", "termos")},
        "trajetoria": [r.get("decisao") for r in rotas],
        "trace_supervisor": client.get_run_url(run=supervisor, project_name=PROJETO) if supervisor else None,
        "tokens_supervisor": getattr(supervisor, "total_tokens", None), "tags_supervisor": getattr(supervisor, "tags", None),
        "traces_especialistas": especialistas,
        "erro_run": run.get("__error__") if isinstance(run, dict) else None,
    }
    historico = json.loads(DESTINO.read_text(encoding="utf-8")) if DESTINO.exists() else []
    historico.append(registro)
    DESTINO.write_text(json.dumps(historico, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps(registro, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
