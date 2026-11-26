"""F5.6: as 4 estratégias de double-texting (multitask_strategy) funcionam no `langgraph dev`?

Para cada estratégia: inicia uma execução lenta (5 s) numa thread e, 1 s depois, envia outra mensagem na mesma
thread com a estratégia. Grava a evidência em double_texting.json.

    (servidor: cd spikes/a2a && langgraph dev --port 2030)    .venv/bin/python spikes/a2a/double_texting.py
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:2030"


def main() -> None:
    lento = httpx.post(f"{BASE}/assistants/search", json={"graph_id": "lento", "limit": 1}).json()[0]["assistant_id"]
    resultados = {}
    for estrategia in ("reject", "enqueue", "interrupt", "rollback"):
        thread = httpx.post(f"{BASE}/threads", json={}).json()["thread_id"]
        primeira = httpx.post(f"{BASE}/threads/{thread}/runs", json={"assistant_id": lento, "input": {"messages": [{"role": "user", "content": "primeira"}]}}).json()
        time.sleep(1)
        segunda = httpx.post(f"{BASE}/threads/{thread}/runs", json={"assistant_id": lento, "multitask_strategy": estrategia,
                                                                    "input": {"messages": [{"role": "user", "content": "segunda"}]}})
        time.sleep(13)  # tempo para as duas terminarem
        runs = httpx.get(f"{BASE}/threads/{thread}/runs").json()
        mensagens = (httpx.get(f"{BASE}/threads/{thread}/state").json().get("values") or {}).get("messages") or []
        resultados[estrategia] = {
            "segunda_http": segunda.status_code,
            "segunda_resposta": (segunda.json() if segunda.status_code < 300 else segunda.text[:200]) if segunda.status_code < 300 else segunda.text[:200],
            "runs": [{"run_id": r["run_id"][-8:], "status": r["status"], "estrategia": r.get("multitask_strategy")} for r in runs],
            "mensagens_no_estado": [m.get("content") for m in mensagens],
            "primeira_run": primeira["run_id"][-8:],
        }
        print(estrategia, json.dumps({k: resultados[estrategia][k] for k in ("segunda_http", "runs", "mensagens_no_estado")}, ensure_ascii=False))
    Path(__file__).with_name("double_texting.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
