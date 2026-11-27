"""Versão hierárquica (F7.5) pela API do Agent Server, com A2A entre três servidores.

Topologia:
- :2025: Tech Lead da versão 2 (assistant `tech_lead_hierarquico`), que chama os 5 subordinados por AgentTool;
- :2026: os coordenadores de célula (`lider_planejamento`, `lider_engenharia`), que chamam os membros por A2A;
- :2024: os 10 especialistas.

Os coordenadores ficam num servidor próprio pelo mesmo motivo da fase 2: no `langgraph dev`, uma run não espera outra
do mesmo servidor.

O roteiro, pelo SDK oficial (langgraph_sdk):

1. manda uma demanda sem projeto. O Requisitos pergunta o projeto; a pergunta sobe do especialista (:2024) ao
   líder (:2026) e ao Tech Lead (:2025), e a resposta desce pelo mesmo caminho;
2. H1 aprova o plano;
3. a célula de engenharia resolve o laço Gerador ↔ qualidade dentro dela;
4. H2 é recusada de propósito, para não gravar nada no backlog real.

Por fim, lê o estado: as rotas do Tech Lead, as trajetórias das células e a autoria das seções do quadro.

Pré-requisito: os três servidores de pé, por exemplo em modo demonstração:

    cd servidores/especialistas  && LLM_PROVIDER=demo langgraph dev --port 2024
    cd servidores/coordenadores  && LLM_PROVIDER=demo FABRICA_TRANSPORTE=a2a FABRICA_A2A_URL=http://127.0.0.1:2024 langgraph dev --port 2026
    cd servidores/supervisor     && LLM_PROVIDER=demo FABRICA_TRANSPORTE=a2a FABRICA_A2A_URL=http://127.0.0.1:2024 \\
                                    FABRICA_A2A_URL_COORDENADORES=http://127.0.0.1:2026 langgraph dev --port 2025

Saída: relatorio/etapa2/fase7_hierarquia_a2a.json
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
DEMANDA = os.getenv("FABRICA_DEMANDA", "Quero que a cobrança registre a data de vencimento e recuse o pagamento depois do vencimento.")
RESPOSTAS = {"pergunta_de_especialista": "PagaFacil",
             "aprovacao_plano": {"decisao": "aprovar", "responsavel": "demonstração F7.5"},
             "escalonamento": {"escolha": "aceitar"},
             "autorizacao_entrega": {"decisao": "rejeitar", "responsavel": "demonstração F7.5", "motivo": "demonstração: nada é publicado"}}


def rodar(cliente, thread_id: str, assistant_id: str, entrada=None, comando=None) -> dict:
    inicio = time.perf_counter()
    cliente.runs.wait(thread_id, assistant_id, input=entrada, command=comando)
    estado = cliente.threads.get_state(thread_id)
    interrupcoes = [i for t in estado.get("tasks") or [] for i in t.get("interrupts") or []]
    return {"valores": estado["values"], "pendente": interrupcoes[0]["value"] if interrupcoes else None, "segundos": round(time.perf_counter() - inicio, 1)}


def main() -> dict:
    cliente = get_sync_client(url=SUP)
    assistant = next(a for a in cliente.assistants.search(graph_id="tech_lead_hierarquico", limit=5))
    thread = cliente.threads.create(metadata={"demonstracao": "F7.5"})
    passos = []
    r = rodar(cliente, thread["thread_id"], assistant["assistant_id"], entrada={"messages": [{"role": "user", "content": DEMANDA}]})
    while r["pendente"]:
        pendente = r["pendente"]
        resposta = RESPOSTAS.get(pendente.get("tipo"), "PagaFacil")
        passos.append({"pausa": pendente.get("tipo"), "agente": pendente.get("agente"), "celula": pendente.get("celula"),
                       "pergunta": pendente.get("pergunta"), "resposta": resposta, "segundos_ate_a_pausa": r["segundos"]})
        r = rodar(cliente, thread["thread_id"], assistant["assistant_id"], comando={"resume": resposta})
    valores = r["valores"]
    quadro = valores.get("quadro") or {}
    saida = {
        "assistant": assistant["assistant_id"], "thread": thread["thread_id"], "pausas": passos,
        "status": (valores.get("saida") or {}).get("status"),
        "rotas_tech_lead": [x.get("decisao") for x in valores.get("rotas") or []],
        "celulas": [{"celula": c["celula"], "trajetoria": [p.get("decisao") for p in c.get("trajetoria") or []]} for c in valores.get("celulas") or []],
        "autoria": {h["secao"]: h["autor"] for h in quadro.get("historico") or []},
        "custos": [{k: c.get(k) for k in ("agente", "coordenador", "transporte", "estado", "duracao_s")} for c in quadro.get("custos") or []],
    }
    destino = RAIZ / "relatorio" / "etapa2" / "fase7_hierarquia_a2a.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(saida, ensure_ascii=False, indent=1))
    return saida


if __name__ == "__main__":
    main()
