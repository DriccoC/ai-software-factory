"""Calibração com dados medidos (F6.7): timeouts do watchdog por agente e pesos do consenso.

Timeouts (insumo da F7.3, watchdog com retry adaptativo): para cada especialista, a distribuição de duração das
tarefas em execuções REAIS (nunca do modo demonstração): a execução real da fase 5 (logs/execucao_real/*/eventos.jsonl),
as saídas da avaliação (relatorio/etapa2/fase6_saidas_*.jsonl) e, se faltar o jsonl, os experimentos no LangSmith.
Timeout proposto = max(base, 1,5 x p95), a regra do plano (seção F7.3).

Pesos do consenso: cada voto (aprova/reprova) de Revisor, QA e Segurança numa rodada é comparado com a verdade
objetiva da rodada: o código existe (commit), a suíte passou no sandbox e não houve veto nem erro de lint. A acurácia
de cada agente vira peso pela regra de votação ponderada ótima (w = log(p / (1 - p)), Nitzan e Paroush, 1982), com
suavização de Laplace e encolhimento para os pesos atuais quando há poucas rodadas. Com poucas rodadas, a
recomendação é manter os pesos e registrar o que os dados indicam.

Uso:  .venv/bin/python scripts/calibrar_fabrica.py      Saída: relatorio/etapa2/fase6_calibracao.json
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from fabrica_agentica.grafo.consenso import PESOS, normalizar_confianca  # noqa: E402

BASE_TIMEOUT_S = 60
TITULOS = {"Requisitos": "requisitos", "Arquiteto": "arquiteto", "Estimador": "estimador", "Gerador de Código": "gerador",
           "Revisor de Código": "revisor", "QA / Testes": "qa", "Segurança": "seguranca", "Documentação": "documentacao",
           "Avaliador / Auditor": "avaliador_auditor", "Entrega": "entrega"}
CONCLUIDO = re.compile(r"completed em ([0-9.]+) s(?: \((\w+)\))?(?:; (aprova|reprova) \(confiança ([0-9.]+)\))?")


def amostras_da_execucao_real() -> tuple[list[dict], list[dict]]:
    duracoes, votos = [], []
    for arquivo in sorted((RAIZ / "logs" / "execucao_real").glob("*/eventos.jsonl")):
        rodada, iteracao = {}, 0
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            ev = json.loads(linha)
            if ev.get("origem") != "supervisor":
                continue
            agente, m = TITULOS.get(ev.get("titulo")), CONCLUIDO.search(str(ev.get("detalhe") or ""))
            if agente and m:
                duracoes.append({"agente": agente, "duracao_s": float(m.group(1)), "fonte": f"execução real {arquivo.parent.name}"})
                if m.group(3) and agente in PESOS:
                    rodada[agente] = {"aprovado": m.group(3) == "aprova", "confianca": normalizar_confianca(float(m.group(4)))}
            if ev.get("titulo") == "Consenso" and rodada:
                iteracao += 1
                # verdade objetiva desta execução: o Gerador não escreveu código em nenhuma rodada (ver docs/fase5)
                votos.append({"fonte": f"execução real {arquivo.parent.name}", "iteracao": iteracao, "verdade_aprovar": False, "votos": rodada})
                rodada = {}
    return duracoes, votos


def amostras_da_avaliacao() -> tuple[list[dict], list[dict]]:
    duracoes, votos = [], []
    for arquivo in sorted((RAIZ / "relatorio" / "etapa2").glob("fase6_saidas_multiagente_*.jsonl")):
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            caso = json.loads(linha)
            saida = caso.get("saida") or {}
            for custo in saida.get("custos") or []:
                if custo.get("estado") == "completed" and custo.get("duracao_s"):
                    duracoes.append({"agente": custo["agente"], "duracao_s": float(custo["duracao_s"]), "fonte": f"{arquivo.stem}:{caso['caso_id']}"})
            for r in saida.get("revisoes") or []:
                testes = r.get("testes") or {}
                verdade = (bool(r.get("commit")) and bool(testes.get("executou")) and not testes.get("falharam") and bool(testes.get("passaram"))
                           and not r.get("veto_seguranca") and not r.get("lint_erros"))
                votos.append({"fonte": f"{arquivo.stem}:{caso['caso_id']}", "iteracao": r.get("iteracao"), "verdade_aprovar": verdade,
                              "votos": {a: {"aprovado": v.get("aprovado"), "confianca": v.get("confianca")}
                                        for a, v in (r.get("votos") or {}).items() if v.get("presente")}})
    return duracoes, votos


def percentil(valores: list[float], p: float) -> float:
    ordenados = sorted(valores)
    if len(ordenados) == 1:
        return ordenados[0]
    pos = (len(ordenados) - 1) * p
    baixo, alto = math.floor(pos), math.ceil(pos)
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * (pos - baixo)


def timeouts(duracoes: list[dict]) -> dict:
    por_agente = defaultdict(list)
    for d in duracoes:
        por_agente[d["agente"]].append(d["duracao_s"])
    saida = {}
    for agente, valores in sorted(por_agente.items()):
        p95 = percentil(valores, 0.95)
        saida[agente] = {"n": len(valores), "p50_s": round(percentil(valores, 0.5), 1), "p95_s": round(p95, 1), "max_s": round(max(valores), 1),
                         "timeout_proposto_s": int(max(BASE_TIMEOUT_S, math.ceil(1.5 * p95)))}
    return saida


def pesos(votos: list[dict], forca_prior: float = 6.0) -> dict:
    """Acurácia por agente -> log-odds -> pesos normalizados; encolhidos para os atuais com `forca_prior` rodadas virtuais."""
    acertos, total = defaultdict(int), defaultdict(int)
    for rodada in votos:
        for agente, v in rodada["votos"].items():
            if v.get("aprovado") is None:
                continue
            total[agente] += 1
            acertos[agente] += int(bool(v["aprovado"]) == rodada["verdade_aprovar"])
    medidos, acuracia = {}, {}
    for agente in PESOS:
        n = total[agente]
        p = (acertos[agente] + 1) / (n + 2)  # Laplace
        acuracia[agente] = {"rodadas": n, "acertos": acertos[agente], "acuracia_suavizada": round(p, 3)}
        medidos[agente] = max(math.log(p / (1 - p)), 0.01)
    soma = sum(medidos.values())
    medidos = {a: w / soma for a, w in medidos.items()}
    n_rodadas = len(votos)
    alfa = n_rodadas / (n_rodadas + forca_prior)
    recomendados = {a: round(alfa * medidos[a] + (1 - alfa) * PESOS[a], 2) for a in PESOS}
    return {"rodadas": n_rodadas, "acuracia": acuracia, "pesos_atuais": PESOS, "pesos_so_dos_dados": {a: round(w, 2) for a, w in medidos.items()},
            "encolhimento_para_os_atuais": round(1 - alfa, 2), "pesos_recomendados": recomendados}


def main() -> None:
    d1, v1 = amostras_da_execucao_real()
    d2, v2 = amostras_da_avaliacao()
    resultado = {"timeouts": {"regra": f"max({BASE_TIMEOUT_S} s, 1,5 x p95)", "amostras": len(d1) + len(d2), "por_agente": timeouts(d1 + d2)},
                 "consenso": pesos(v1 + v2), "fontes": sorted({d["fonte"].split(":")[0] for d in d1 + d2})}
    destino = RAIZ / "relatorio" / "etapa2" / "fase6_calibracao.json"
    destino.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(resultado, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
