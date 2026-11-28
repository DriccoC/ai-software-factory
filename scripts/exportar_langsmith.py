"""Exporta da API do LangSmith (só leitura) o registro de avaliação e monitoramento da fábrica (F8.3).

Grava em relatorio/etapa2/fase8_langsmith.json:

- o projeto de tracing e o dataset `fabrica-demandas` (exemplos por categoria);
- os experimentos ligados ao dataset, com a média de cada avaliador calculada a partir do feedback gravado;
- a fila de anotação humana, com as notas humanas que já existirem;
- a árvore dos traces do erro real 1 (antes, depois e depois sem fila), a partir dos links de fase6_monitoramento.json.

Exige LANGSMITH_API_KEY no .env. Uso:  .venv/bin/python scripts/exportar_langsmith.py
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
PASTA = RAIZ / "relatorio" / "etapa2"
URL = "https://smith.langchain.com"
CHAVES_HUMANAS = ("aderencia_humana", "trajetoria_humana")


def _segundos(run) -> float | None:
    return round((run.end_time - run.start_time).total_seconds(), 1) if run.end_time and run.start_time else None


def arvore(run, nivel: int = 0, limite: int = 2) -> dict:
    no = {"nome": run.name, "tipo": run.run_type, "segundos": _segundos(run), "tags": [t for t in (run.tags or []) if t.startswith(("agente", "skill", "fabrica"))]}
    if nivel < limite:
        no["filhos"] = [arvore(f, nivel + 1, limite) for f in run.child_runs or []]
    return no


def experimentos(client, dataset_id) -> list[dict]:
    saida = []
    for projeto in client.list_projects(reference_dataset_id=dataset_id):
        runs = list(client.list_runs(project_id=projeto.id, is_root=True))
        notas: dict[str, list[float]] = defaultdict(list)
        for feedback in client.list_feedback(run_ids=[r.id for r in runs]) if runs else []:
            if feedback.score is not None:
                notas[feedback.key].append(float(feedback.score))
        saida.append({"nome": projeto.name, "id": str(projeto.id), "inicio": str(projeto.start_time)[:16], "runs": len(runs),
                      "erros": sum(1 for r in runs if r.error), "url": f"{URL}/o/{projeto.tenant_id}/projects/p/{projeto.id}",
                      "medias": {k: round(statistics.mean(v), 3) for k, v in sorted(notas.items())},
                      "casos_por_avaliador": {k: len(v) for k, v in sorted(notas.items())}})
    return sorted(saida, key=lambda e: e["inicio"])


def main() -> dict:
    from dotenv import load_dotenv
    from langsmith import Client

    load_dotenv(RAIZ / ".env")
    client = Client()
    dataset = next(iter(client.list_datasets(dataset_name="fabrica-demandas")))
    exemplos = list(client.list_examples(dataset_id=dataset.id))
    projeto = next(iter(client.list_projects(name="ai-software-factory")))
    fila = next(iter(client.list_annotation_queues(name="fabrica-revisao-humana")), None)
    registro = {
        "projeto_tracing": {"nome": projeto.name, "url": f"{URL}/o/{projeto.tenant_id}/projects/p/{projeto.id}"},
        "dataset": {"nome": dataset.name, "id": str(dataset.id), "exemplos": len(exemplos),
                    "url": f"{URL}/o/{projeto.tenant_id}/datasets/{dataset.id}",
                    "por_categoria": dict(Counter((e.metadata or {}).get("categoria", "?") for e in exemplos))},
        "experimentos": experimentos(client, dataset.id),
    }
    if fila:
        runs = list(client.list_runs_from_annotation_queue(fila.id))
        humanas = [f for f in client.list_feedback(run_ids=[r.id for r in runs]) if f.key in CHAVES_HUMANAS] if runs else []
        registro["fila_anotacao"] = {"nome": fila.name, "url": f"{URL}/o/{projeto.tenant_id}/annotation-queues/{fila.id}",
                                     "casos": [(r.inputs or {}).get("caso_id") for r in runs],
                                     "notas_humanas": [{"run": str(f.run_id), "chave": f.key, "nota": f.score, "comentario": f.comment} for f in humanas]}
    traces = {}
    for monitorado in json.loads((PASTA / "fase6_monitoramento.json").read_text(encoding="utf-8")):
        achado = re.search(r"/r/([0-9a-f-]+)", monitorado.get("trace_supervisor") or "")
        if achado:
            run = client.read_run(achado.group(1), load_child_runs=True)
            traces[monitorado["rotulo"]] = {"url": monitorado["trace_supervisor"].split("?")[0], "nota": monitorado["nota"], "arvore": arvore(run)}
    registro["erro_1_traces"] = traces
    (PASTA / "fase8_langsmith.json").write_text(json.dumps(registro, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in registro.items() if k != "erro_1_traces"}, ensure_ascii=False, indent=1)[:4000])
    return registro


if __name__ == "__main__":
    main()
