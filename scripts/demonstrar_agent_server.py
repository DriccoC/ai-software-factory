"""Deployment local da fábrica (F6.1): uma demanda inteira pela API do Agent Server, com assistants, threads e runs.

Topologia (a mesma de produção, ver docs/fase2-especificacao-geracao.md):
- :2025 — Agent Server do supervisor (assistant `tech_lead`), que delega por A2A ao
- :2024 — Agent Server dos 10 especialistas (um assistant, um Agent Card e um endpoint /a2a cada).

O roteiro, pelo SDK oficial (langgraph_sdk):
1. assistants: lista os 11, com versão, tags de tracing (config) e Agent Card;
2. threads: cria a conversa com metadados de quem pede;
3. runs: dispara a demanda em streaming (updates + custom), até a pausa H1 (interrupt);
4. retoma com Command(resume) em novos runs: H1 aprovar, H2 autorizar (ou rejeitar, se a auditoria não for fiel);
5. lê o estado final da thread (EntregaFabrica), o histórico de runs e as threads privadas dos especialistas no outro
   servidor (o contextId do A2A é o thread_id lá).

Pré-requisito: os dois servidores de pé e registrados (scripts/registrar_agentes.py). Saída:
relatorio/etapa2/fase6_agent_server_<provedor>.json
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from langgraph_sdk import get_sync_client  # noqa: E402

SUP = os.getenv("FABRICA_SUPERVISOR_URL", "http://127.0.0.1:2025")
ESP = os.getenv("FABRICA_A2A_URL", "http://127.0.0.1:2024")
DEMANDA = os.getenv("FABRICA_DEMANDA", "No PagaFacil, quero registrar a data de vencimento na cobrança e recusar o pagamento depois do vencimento.")


def assistants(cliente, base: str) -> list[dict]:
    import httpx

    lista = []
    for a in cliente.assistants.search(limit=20):
        card = httpx.get(f"{base}/.well-known/agent-card.json", params={"assistant_id": a["assistant_id"]}, timeout=30).json()
        lista.append({"graph_id": a["graph_id"], "assistant_id": a["assistant_id"], "nome": a["name"], "versao": a["version"],
                      "tags": (a.get("config") or {}).get("tags"), "agent_card": card.get("url"), "streaming": card.get("capabilities", {}).get("streaming")})
    return lista


def executar_run(cliente, thread_id: str, assistant_id: str, **kwargs) -> dict:
    inicio, eventos = time.perf_counter(), {"updates": 0, "custom": 0}
    passos = []
    for parte in cliente.runs.stream(thread_id, assistant_id, stream_mode=["updates", "custom"], **kwargs):
        if parte.event in eventos:
            eventos[parte.event] += 1
            if parte.event == "custom" and isinstance(parte.data, dict) and parte.data.get("titulo"):
                passos.append(f"{parte.data['titulo']}: {str(parte.data.get('detalhe'))[:100]}")
    estado = cliente.threads.get_state(thread_id)
    interrupcoes = [i for t in estado.get("tasks") or [] for i in t.get("interrupts") or []]
    return {"segundos": round(time.perf_counter() - inicio, 1), "eventos": eventos, "passos": passos,
            "pendente": interrupcoes[0]["value"] if interrupcoes else None, "proximos_nos": estado.get("next")}


def resposta_para(pendente: dict):
    tipo = pendente.get("tipo")
    if tipo == "aprovacao_plano":
        return {"decisao": "aprovar", "responsavel": "Adriano (roteiro F6.1)", "observacoes": "aprovado pela API do Agent Server"}
    if tipo == "autorizacao_entrega":
        fiel = (pendente.get("auditoria") or {}).get("fiel")
        return {"decisao": "autorizar" if fiel else "rejeitar", "responsavel": "Adriano (roteiro F6.1)",
                "motivo": "auditoria fiel" if fiel else "auditoria não fiel"}
    if tipo == "escalonamento":
        return {"escolha": "encerrar"}
    if tipo == "orcamento":
        return {"decisao": "encerrar", "responsavel": "Adriano (roteiro F6.1)"}
    return "Siga com a sua melhor suposição e registre a premissa."


def main() -> None:
    from fabrica_agentica.config import provedor
    from fabrica_agentica.observabilidade.rastreio import contextos_da_demanda

    sup, esp = get_sync_client(url=SUP), get_sync_client(url=ESP)
    evidencia: dict = {"provedor": provedor(), "gerado_em": time.strftime("%Y-%m-%d %H:%M"), "servidores": {"supervisor": SUP, "especialistas": ESP}}
    evidencia["assistants"] = {"supervisor": assistants(sup, SUP), "especialistas": assistants(esp, ESP)}
    tech_lead = next(a for a in evidencia["assistants"]["supervisor"] if a["graph_id"] == "tech_lead")["assistant_id"]

    thread = sup.threads.create(metadata={"usuario": "adriano", "canal": "api", "roteiro": "F6.1"})
    evidencia["thread"] = {"thread_id": thread["thread_id"], "metadata": thread["metadata"]}
    rodadas = [executar_run(sup, thread["thread_id"], tech_lead, input={"messages": [{"role": "user", "content": DEMANDA}]},
                            metadata={"roteiro": "F6.1", "passo": "demanda"})]
    while rodadas[-1]["pendente"] and len(rodadas) < 8:
        pendente = rodadas[-1]["pendente"]
        resposta = resposta_para(pendente)
        rodadas[-1]["decisao_humana"] = {"tipo": pendente.get("tipo"), "resposta": resposta}
        rodadas.append(executar_run(sup, thread["thread_id"], tech_lead, command={"resume": resposta},
                                    metadata={"roteiro": "F6.1", "passo": f"resume:{pendente.get('tipo')}"}))
    evidencia["runs"] = rodadas

    valores = sup.threads.get_state(thread["thread_id"])["values"]
    saida = valores.get("saida") or {}
    evidencia["saida"] = {k: saida.get(k) for k in ("demanda_id", "status", "projeto", "entrega", "aprovacoes", "custo", "falhas", "tempo_por_agente_s")}
    evidencia["historico_de_runs"] = [{"run_id": r["run_id"], "status": r["status"], "multitask_strategy": r.get("multitask_strategy"),
                                       "passo": (r.get("metadata") or {}).get("passo")} for r in sup.runs.list(thread["thread_id"], limit=20)]
    threads_privadas = {}
    for agente, context_id in contextos_da_demanda(saida.get("demanda_id") or valores.get("demanda_id") or "").items():
        try:
            estado = esp.threads.get_state(context_id)
            threads_privadas[agente] = {"thread_id": context_id, "tem_resultado": bool((estado.get("values") or {}).get("resultado"))}
        except Exception:  # o agente não foi acionado nesta demanda
            continue
    evidencia["threads_dos_especialistas"] = threads_privadas

    destino = RAIZ / "relatorio" / "etapa2" / f"fase6_agent_server_{provedor()}.json"
    destino.write_text(json.dumps(evidencia, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"assistants: {len(evidencia['assistants']['supervisor'])} no supervisor, {len(evidencia['assistants']['especialistas'])} nos especialistas")
    for i, r in enumerate(rodadas):
        print(f"run {i + 1}: {r['segundos']} s, eventos {r['eventos']}, pausa={(r['pendente'] or {}).get('tipo')}, decisão={r.get('decisao_humana', {}).get('resposta')}")
    print(f"status final: {saida.get('status')} · PR: {((saida.get('entrega') or {}).get('pr') or {}).get('url')}")
    print(f"threads privadas no servidor dos especialistas: {sorted(threads_privadas)}")
    print(f"evidência: {destino.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
