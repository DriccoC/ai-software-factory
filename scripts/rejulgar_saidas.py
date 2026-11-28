"""Rejulga as saídas gravadas da avaliação com o juiz corrigido (fase 8), sem rodar a fábrica de novo.

Achado ao documentar o juiz (docs/juiz-automatico.md): o Qwen 2.5 14B escrevia `"nota": 1` também quando marcava
`aderente: false` e listava pontos faltantes, e nenhuma nota gravada era intermediária. A correção
(`conferir_nota` em agentes/avaliador_auditor/agente.py) calcula a nota pelas listas do próprio juiz. Este script
reaplica os dois avaliadores LLM-as-judge (`resposta_aderencia_spec` e `passo_qualidade_adr`) às saídas gravadas de
cada versão avaliada (as mesmas de scripts/comparar_sistemas.py) e grava, por caso, a nota antiga, a nota do modelo e a
nota nova com as listas que a explicam.

Exige o mesmo juiz da avaliação: LLM_PROVIDER=ollama (Qwen 2.5 14B). O tracing fica desligado.

Uso:  .venv/bin/python scripts/rejulgar_saidas.py [versão ...]        Saída: relatorio/etapa2/fase8_rejulgamento.json
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path

os.environ.setdefault("LLM_PROVIDER", "ollama")
os.environ["LANGSMITH_TRACING"] = "false"
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
SAIDA = RAIZ / "relatorio" / "etapa2" / "fase8_rejulgamento.json"


def rejulgar(caso_id: str, registro: dict) -> dict:
    from evals.avaliadores import _texto_da_saida
    from evals.dataset import CASOS
    from fabrica_agentica.agentes.avaliador_auditor.agente import julgar_saida

    caso = next(c for c in CASOS if c["id"] == caso_id)
    s, antigas = registro["saida"], registro["notas"]
    resultado = {"categoria": caso["categoria"]}
    criterios = [("resposta_aderencia_spec", "aderencia", None if s.get("erro") else _texto_da_saida(s))]
    if s.get("sistema") == "multiagente" and s.get("adr"):
        criterios.append(("passo_qualidade_adr", "adr", json.dumps(s["adr"], ensure_ascii=False)))
    for chave, criterio, texto in criterios:
        if texto is None:
            resultado[chave] = {"antiga": antigas.get(chave), "nova": 0.0, "motivo": "execução falhou"}
            continue
        j = julgar_saida(caso["input"], caso["referencia"], texto, criterio=criterio)
        resultado[chave] = {"antiga": antigas.get(chave), "modelo": j["nota_modelo"], "nova": j["nota"], "aderente": j["aderente"],
                            "atendidos": j["pontos_atendidos"], "faltantes": j["pontos_faltantes"], "erros": j["erros_factuais"],
                            "justificativa": j["justificativa"]}
    return resultado


def resumo(casos: dict) -> dict:
    saida = {}
    for chave in ("resposta_aderencia_spec", "passo_qualidade_adr"):
        linhas = [c[chave] for c in casos.values() if chave in c]
        antigas = [x["antiga"] for x in linhas if x.get("antiga") is not None]
        novas = [x["nova"] for x in linhas if x.get("nova") is not None]
        if linhas:
            saida[chave] = {"casos": len(linhas), "media_antiga": round(statistics.mean(antigas), 3) if antigas else None,
                            "media_nova": round(statistics.mean(novas), 3) if novas else None,
                            "inconsistentes_antes": sum(1 for x in linhas if x.get("modelo") == 1 and x.get("aderente") is False),
                            "notas_intermediarias": sum(1 for x in novas if 0 < x < 1)}
    return saida


def main() -> dict:
    from scripts.comparar_sistemas import VERSOES, carregar

    versoes = sys.argv[1:] or list(VERSOES)
    resultado = json.loads(SAIDA.read_text(encoding="utf-8")) if SAIDA.exists() else {"juiz": None, "versoes": {}}
    resultado["juiz"] = f"{os.getenv('LLM_PROVIDER')}:{os.getenv('OLLAMA_MODEL_JUIZ', os.getenv('OLLAMA_MODEL', 'qwen2.5:14b'))}"
    for versao in versoes:
        inicio, casos = time.perf_counter(), {}
        for i, (caso_id, registro) in enumerate(sorted(carregar(VERSOES[versao]).items()), 1):
            casos[caso_id] = rejulgar(caso_id, registro)
            a = casos[caso_id]["resposta_aderencia_spec"]
            print(f"[{versao} {i}] {caso_id}: aderência {a.get('antiga')} -> {a.get('nova')} (modelo {a.get('modelo')})", flush=True)
        resultado["versoes"][versao] = {"minutos": round((time.perf_counter() - inicio) / 60, 1), "resumo": resumo(casos), "casos": casos}
        SAIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")  # grava a cada versão
        print(versao, json.dumps(resultado["versoes"][versao]["resumo"], ensure_ascii=False), flush=True)
    return resultado


if __name__ == "__main__":
    main()
