"""Verificação de ponta a ponta da fase 2 e evidência em relatorio/etapa2/fase2_<modo>.json.

Modos:
- local:    supervisor e especialistas neste processo (especialistas como subgrafos).
- cliente:  supervisor neste processo; especialistas no Agent Server, chamados por A2A.
- servidor: o supervisor também roda no Agent Server (assistant "tech_lead", threads e runs) e chama os
            especialistas por A2A. Suba o servidor com FABRICA_TRANSPORTE=a2a.

    .venv/bin/python scripts/verificar_fase2.py cliente
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("LANGSMITH_PROJECT", "ai-software-factory")

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from fabrica_agentica.config import provedor  # noqa: E402

BASE = os.getenv("FABRICA_A2A_URL", "http://127.0.0.1:2024").rstrip("/")  # servidor dos especialistas
SUP = os.getenv("FABRICA_SUPERVISOR_URL", BASE).rstrip("/")  # servidor do supervisor (modo servidor)
DEMANDA = os.getenv("FABRICA_DEMANDA", "Quero um endpoint para estornar pagamentos já pagos no PagaFacil, devolvendo o valor ao pagador.")
SEM_PROJETO = "Quero exportar relatórios em PDF."
SAIDA = RAIZ / "relatorio" / "etapa2"


def _resumo(r: dict) -> dict:
    q = r.get("quadro") or {}
    return {
        "rotas": [{k: x.get(k) for k in ("decisao", "skill", "sugerido", "corrigida", "justificativa")} for x in r.get("rotas", [])],
        "secoes_preenchidas": [s for s in ("triagem", "especificacao", "arquitetura", "estimativa", "codigo") if q.get(s)],
        "custos": q.get("custos"),
        "escritas": [(h["autor"], h["secao"]) for h in q.get("historico", [])],
        "codigo": {k: (q.get("codigo") or {}).get(k) for k in ("branch", "commit", "arquivos_alterados", "declarados_sem_alteracao")} if q.get("codigo") else None,
        "pendente": r.get("pendente"),
        "resposta": r.get("resposta"),
        "duracao_s": r.get("duracao_s"),
    }


def modo_processo(transporte) -> dict:
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    fabrica = Fabrica(transporte=transporte, checkpointer=InMemorySaver())
    completa = fabrica.enviar(DEMANDA, "verif-completa")
    pergunta = fabrica.enviar(SEM_PROJETO, "verif-pergunta")
    retomada = fabrica.responder("verif-pergunta", "AppCampo") if pergunta.get("pendente") else pergunta
    return {"demanda_completa": _resumo(completa), "pergunta_do_especialista": _resumo(pergunta), "apos_resposta": _resumo(retomada)}


def _run(thread_id: str, assistant_id: str, corpo: dict) -> dict:
    return httpx.post(f"{SUP}/threads/{thread_id}/runs/wait", json={"assistant_id": assistant_id, **corpo}, timeout=1800).raise_for_status().json()


def _estado(thread_id: str) -> dict:
    return httpx.get(f"{SUP}/threads/{thread_id}/state", timeout=60).raise_for_status().json()


def _resumo_servidor(thread_id: str, inicio: float) -> dict:
    estado = _estado(thread_id)
    valores = estado.get("values") or {}
    interrupcoes = [i.get("value") for t in estado.get("tasks", []) for i in t.get("interrupts", [])]
    mensagens = valores.get("messages") or []
    return _resumo({"quadro": valores.get("quadro"), "rotas": [x for x in valores.get("rotas", []) if x.get("demanda_id") == valores.get("demanda_id")],
                    "pendente": interrupcoes[0] if interrupcoes else None,
                    "resposta": "" if interrupcoes else (mensagens[-1].get("content") if mensagens else ""),
                    "duracao_s": round(time.perf_counter() - inicio, 2)})


def modo_servidor() -> dict:
    tech_lead = httpx.post(f"{SUP}/assistants/search", json={"graph_id": "tech_lead", "limit": 1}, timeout=30).raise_for_status().json()[0]["assistant_id"]
    saida = {}
    for nome, texto, resposta in (("demanda_completa", DEMANDA, None), ("pergunta_do_especialista", SEM_PROJETO, "AppCampo")):
        thread = httpx.post(f"{SUP}/threads", json={}, timeout=30).raise_for_status().json()["thread_id"]
        inicio = time.perf_counter()
        _run(thread, tech_lead, {"input": {"messages": [{"role": "user", "content": texto}]}})
        saida[nome] = _resumo_servidor(thread, inicio) | {"thread_id": thread}
        if resposta and saida[nome]["pendente"]:
            inicio = time.perf_counter()
            _run(thread, tech_lead, {"command": {"resume": resposta}})
            saida["apos_resposta"] = _resumo_servidor(thread, inicio) | {"thread_id": thread}
    return saida


def cartoes() -> list[dict]:
    lista = []
    for a in httpx.post(f"{BASE}/assistants/search", json={"limit": 20}, timeout=30).raise_for_status().json():
        card = httpx.get(f"{BASE}/.well-known/agent-card.json", params={"assistant_id": a["assistant_id"]}, timeout=30).json()
        lista.append({"grafo": a["graph_id"], "nome": card.get("name"), "url": card.get("url"),
                      "skills_fabrica": [s["id"] for s in (a.get("metadata") or {}).get("fabrica", {}).get("skills", [])]})
    return lista


def main() -> None:
    modo = sys.argv[1] if len(sys.argv) > 1 else "cliente"
    SAIDA.mkdir(parents=True, exist_ok=True)
    resultado: dict = {"modo": modo, "provedor": provedor(), "gerado_em": time.strftime("%Y-%m-%d %H:%M")}
    if modo == "local":
        from fabrica_agentica.a2a.transporte import TransporteLocal

        resultado |= modo_processo(TransporteLocal(checkpointer=InMemorySaver()))
    elif modo == "cliente":
        from fabrica_agentica.a2a.transporte import TransporteA2A

        resultado |= {"agent_cards": cartoes()} | modo_processo(TransporteA2A(BASE))
    else:
        resultado |= {"agent_cards": cartoes()} | modo_servidor()
    destino = SAIDA / f"fase2_{modo}_{provedor()}.json"
    destino.write_text(json.dumps(resultado, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    for chave in ("demanda_completa", "pergunta_do_especialista", "apos_resposta"):
        r = resultado.get(chave) or {}
        print(f"== {chave}: rotas={[x['decisao'] for x in r.get('rotas', [])]} secoes={r.get('secoes_preenchidas')} "
              f"transportes={sorted({c.get('transporte') for c in (r.get('custos') or [])})} pendente={bool(r.get('pendente'))} {r.get('duracao_s')}s")
    print(f"Evidência: {destino}")


if __name__ == "__main__":
    main()
