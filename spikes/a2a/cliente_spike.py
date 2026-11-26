"""Cliente do spike F1.6: exercita o A2A nativo do Agent Server e grava a evidência em resultado_spike.json.

Uso (com o servidor de spikes/a2a rodando em http://127.0.0.1:2024):
    .venv/bin/python spikes/a2a/cliente_spike.py
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:2024"
SAIDA = Path(__file__).with_name("resultado_spike.json")


def assistants() -> dict[str, str]:
    r = httpx.post(f"{BASE}/assistants/search", json={"limit": 20}).raise_for_status().json()
    return {a["graph_id"]: a["assistant_id"] for a in r}


def contexto(demanda: str) -> str:
    """O contextId do A2A vira thread_id e precisa ser UUID: derivamos um UUID estável da demanda."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ai-software-factory/{demanda}"))


def rpc(assistant_id: str, metodo: str, mensagem: dict) -> dict:
    corpo = {"jsonrpc": "2.0", "id": uuid.uuid4().hex[:8], "method": metodo, "params": {"message": mensagem}}
    return httpx.post(f"{BASE}/a2a/{assistant_id}", json=corpo, timeout=60).raise_for_status().json()


def stream(assistant_id: str, mensagem: dict) -> list[dict]:
    corpo = {"jsonrpc": "2.0", "id": "s1", "method": "message/stream", "params": {"message": mensagem}}
    eventos = []
    with httpx.stream("POST", f"{BASE}/a2a/{assistant_id}", json=corpo, timeout=60, headers={"Accept": "text/event-stream"}) as r:
        for linha in r.iter_lines():
            if linha.startswith("data:"):
                eventos.append(json.loads(linha[5:].strip()))
    return eventos


def resumo_tarefa(res: dict) -> dict:
    r = res.get("result", {})
    return {
        "kind": r.get("kind"),
        "estado": r.get("status", {}).get("state"),
        "taskId": r.get("id"),
        "contextId": r.get("contextId"),
        "artefatos": [p.get("text") or p.get("data") for a in r.get("artifacts", []) for p in a.get("parts", [])],
        "erro": res.get("error"),
    }


def main() -> None:
    ids = assistants()
    resultado: dict = {"servidor": BASE, "assistants": ids, "verificacoes": {}}
    v = resultado["verificacoes"]

    card = httpx.get(f"{BASE}/.well-known/agent-card.json", params={"assistant_id": ids["eco"]}).json()
    v["agent_card"] = {"name": card.get("name"), "url": card.get("url"), "streaming": card.get("capabilities", {}).get("streaming"),
                       "protocolos": card.get("supportedInterfaces"), "skills": card.get("skills")}

    ctx = contexto("demanda-042")
    msg = {"role": "user", "messageId": uuid.uuid4().hex, "contextId": ctx,
           "parts": [{"kind": "text", "text": "Especifique a demanda."},
                     {"kind": "data", "data": {"tarefa": {"skill": "especificar_demanda", "projeto": "Portal", "pontos_max": 8}}}]}
    inicio = time.perf_counter()
    v["send_text_e_data"] = resumo_tarefa(rpc(ids["eco"], "message/send", msg)) | {"duracao_s": round(time.perf_counter() - inicio, 3)}

    eventos = stream(ids["eco"], {**msg, "messageId": uuid.uuid4().hex, "contextId": contexto("demanda-043")})
    v["stream"] = {"eventos": len(eventos), "tipos": [e.get("result", {}).get("kind") for e in eventos],
                   "estados": [e.get("result", {}).get("status", {}).get("state") for e in eventos if e.get("result", {}).get("status")]}

    ctx_p = contexto("demanda-044")
    pedido = resumo_tarefa(rpc(ids["pergunta"], "message/send",
                               {"role": "user", "messageId": uuid.uuid4().hex, "contextId": ctx_p, "parts": [{"kind": "text", "text": "Planeje a demanda."}]}))
    v["input_required"] = pedido
    retomada = resumo_tarefa(rpc(ids["pergunta"], "message/send",
                                 {"role": "user", "messageId": uuid.uuid4().hex, "contextId": ctx_p, "taskId": pedido["taskId"],
                                  "parts": [{"kind": "data", "data": {"resume": "Portal"}}]}))
    v["retomada_com_resume"] = retomada

    erro_ctx = rpc(ids["eco"], "message/send", {"role": "user", "messageId": uuid.uuid4().hex, "contextId": "demanda-042",
                                               "parts": [{"kind": "text", "text": "x"}]})
    v["contextId_nao_uuid"] = erro_ctx.get("error")

    SAIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(v, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
