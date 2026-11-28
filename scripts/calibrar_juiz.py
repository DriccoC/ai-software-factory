"""Calibração do juiz automático contra as notas humanas da fila de anotação do LangSmith (F6.5 e fase 8).

Para cada run da fila `fabrica-revisao-humana` que já tenha nota humana, compara no **mesmo run** (a mesma saída que a
pessoa viu):

- `aderencia_humana` × a nota do juiz gravada na hora (`resposta_aderencia_spec`, juiz antigo) e × a nota do juiz
  corrigido (`conferir_nota`), recalculada agora sobre as saídas do run;
- `trajetoria_humana` × `trajetoria_agentes` (agentevals).

Medidas: erro absoluto médio, concordância no veredito (nota >= 0,5) e a lista caso a caso. Sem nenhuma nota humana,
o script só informa o que falta. O juiz recalculado exige o mesmo provedor da avaliação (LLM_PROVIDER=ollama).

Uso:  .venv/bin/python scripts/calibrar_juiz.py          Saída: relatorio/etapa2/fase8_calibracao_juiz.json
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from pathlib import Path

os.environ.setdefault("LLM_PROVIDER", "ollama")
os.environ["LANGSMITH_TRACING"] = "false"
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
SAIDA = RAIZ / "relatorio" / "etapa2" / "fase8_calibracao_juiz.json"
FILA = "fabrica-revisao-humana"
PARES = {"aderencia_humana": "resposta_aderencia_spec", "trajetoria_humana": "trajetoria_agentes"}


def concordancia(pares: list[tuple[float, float]]) -> dict:
    if not pares:
        return {"casos": 0}
    return {"casos": len(pares), "erro_absoluto_medio": round(statistics.mean(abs(a - b) for a, b in pares), 3),
            "concordancia_no_veredito": round(sum((a >= 0.5) == (b >= 0.5) for a, b in pares) / len(pares), 3)}


def main() -> dict:
    from dotenv import load_dotenv
    from langsmith import Client

    from evals.avaliadores import _texto_da_saida
    from evals.dataset import CASOS
    from fabrica_agentica.agentes.avaliador_auditor.agente import julgar_saida

    load_dotenv(RAIZ / ".env")
    client = Client()
    fila = next(iter(client.list_annotation_queues(name=FILA)))
    runs = list(client.list_runs_from_annotation_queue(fila.id))
    feedback: dict[str, dict[str, float]] = {}
    for f in client.list_feedback(run_ids=[r.id for r in runs]):
        if f.score is not None:
            feedback.setdefault(str(f.run_id), {})[f.key] = float(f.score)
    linhas = []
    for run in runs:
        notas = feedback.get(str(run.id), {})
        if not any(k in notas for k in PARES):
            continue
        caso = next(c for c in CASOS if c["id"] == (run.inputs or {}).get("caso_id"))
        linha = {"caso_id": caso["id"], "run": str(run.id), **{k: notas.get(k) for k in [*PARES, *PARES.values()]}}
        if "aderencia_humana" in notas and run.outputs:
            j = julgar_saida(caso["input"], caso["referencia"], _texto_da_saida(run.outputs))
            linha |= {"juiz_corrigido": j["nota"], "juiz_corrigido_modelo": j["nota_modelo"], "faltantes": j["pontos_faltantes"]}
        linhas.append(linha)
    if not linhas:
        print(f"Nenhuma nota humana na fila {FILA!r} ({len(runs)} runs). Dê as notas em "
              f"aderencia_humana e trajetoria_humana no LangSmith e rode de novo.")
        return {}
    resultado = {
        "fila": FILA, "casos_com_nota_humana": len(linhas),
        "aderencia": {
            "juiz_antigo": concordancia([(x["aderencia_humana"], x["resposta_aderencia_spec"]) for x in linhas
                                         if x.get("aderencia_humana") is not None and x.get("resposta_aderencia_spec") is not None]),
            "juiz_corrigido": concordancia([(x["aderencia_humana"], x["juiz_corrigido"]) for x in linhas
                                            if x.get("aderencia_humana") is not None and x.get("juiz_corrigido") is not None]),
        },
        "trajetoria": concordancia([(x["trajetoria_humana"], x["trajetoria_agentes"]) for x in linhas
                                    if x.get("trajetoria_humana") is not None and x.get("trajetoria_agentes") is not None]),
        "casos": linhas,
    }
    SAIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in resultado.items() if k != "casos"}, ensure_ascii=False, indent=1))
    return resultado


if __name__ == "__main__":
    main()
