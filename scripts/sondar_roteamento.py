"""Roteamento da entrada, antes e depois da F7.2: o classificador antigo contra o Agent Router com grafo de capacidades.

Para cada mensagem, o que importa é o caminho: "demanda" (abre demanda e aciona os especialistas) ou "consulta" (Tech
Lead ReAct da fase 1). Três conjuntos:

- **fase6:** as 21 entradas do dataset `fabrica-demandas` (20 demandas e 1 consulta). Foram elas que revelaram os 3
  desvios, então medem a correção, mas não são um teste independente.
- **etapa1:** as consultas do conjunto de avaliação da etapa 1 (observabilidade/avaliacao.py), para checar que o novo
  roteador não manda consulta para o caminho de demanda.
- **novas:** frases escritas antes de rodar esta sonda, que não aparecem em nenhum prompt nem dataset: o teste de
  generalização.

Uso:  LLM_PROVIDER=ollama .venv/bin/python scripts/sondar_roteamento.py
Saída: relatorio/etapa2/fase7_roteamento_entrada.json
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")

NOVAS = [
    ("No AppCampo, quero que o técnico assine o relatório de visita com o dedo na tela.", "demanda"),
    ("No Portal, quero um painel com o consumo mensal do cliente em gráfico de barras.", "demanda"),
    ("No PagaFacil, quero gerar boletos em lote a partir de uma planilha, usando a openpyxl.", "demanda"),
    ("Precisamos que o Portal mande notificação push quando a fatura fechar.", "demanda"),
    ("No PagaFacil, o webhook de confirmação está duplicando pagamentos; precisa corrigir.", "demanda"),
    ("Quero integrar o AppCampo com o Google Maps para traçar a rota das visitas do dia.", "demanda"),
    ("No Portal, quero trocar a requests pela httpx no cliente que busca as faturas.", "demanda"),
    ("No PagaFacil, quero um relatório mensal de inadimplência por região.", "demanda"),
    ("Quantas histórias o PagaFacil tem no backlog sem sprint?", "consulta"),
    ("A httpx 0.27 tem vulnerabilidade conhecida?", "consulta"),
    ("Qual a cobertura mínima de testes que o manual exige?", "consulta"),
    ("Quem do time do Portal está alocado na sprint 13?", "consulta"),
    ("O PagaFacil já tem relatório de divergências de conciliação?", "consulta"),
]


def conjuntos() -> dict[str, list[tuple[str, str]]]:
    from evals.dataset import CASOS
    from fabrica_agentica.observabilidade.avaliacao import CASOS as CASOS_ETAPA1

    fase6 = [(c["input"], "consulta" if c.get("consulta") else "demanda") for c in CASOS]
    etapa1 = [(c["input"], "consulta") for c in CASOS_ETAPA1 if c["categoria"] != "planejamento"]
    return {"fase6": fase6, "etapa1": etapa1, "novas": NOVAS}


def caminho_antigo(mensagem: str) -> tuple[str, str]:
    from fabrica_agentica.memoria import intencao as fluxo

    reconhecido = fluxo.reconhecer(mensagem, {})
    return ("demanda" if reconhecido.intencao == "planejar_demanda" else "consulta"), reconhecido.intencao


def caminho_novo(mensagem: str) -> tuple[str, str]:
    from fabrica_agentica.agentes.tech_lead import agent_router, supervisor

    rota = agent_router.rotear(mensagem, [supervisor.CARTAO, *supervisor._cartoes().values()], {})
    caminho = "demanda" if rota.skill == "atender_demanda" else ("consulta" if rota.suportada else "recusada")
    return caminho, f"{rota.intencao.acao}:{rota.intencao.recurso}"


def main() -> None:
    linhas, resumo = [], {}
    for nome, casos in conjuntos().items():
        acertos = {"antigo": 0, "novo": 0}
        for mensagem, esperado in casos:
            t0 = time.perf_counter()
            antigo, intencao_antiga = caminho_antigo(mensagem)
            t1 = time.perf_counter()
            novo, intencao_nova = caminho_novo(mensagem)
            t2 = time.perf_counter()
            acertos["antigo"] += antigo == esperado
            acertos["novo"] += novo == esperado
            linhas.append({"conjunto": nome, "mensagem": mensagem, "esperado": esperado, "antigo": antigo, "intencao_antiga": intencao_antiga,
                           "novo": novo, "intencao_nova": intencao_nova, "s_antigo": round(t1 - t0, 1), "s_novo": round(t2 - t1, 1)})
            marca = lambda c: "ok" if c == esperado else "ERRO"  # noqa: E731
            print(f"[{nome}] {mensagem[:70]:70} esperado={esperado:8} antigo={antigo}({marca(antigo)}) novo={novo}({marca(novo)}) {intencao_nova}", flush=True)
        resumo[nome] = {"casos": len(casos), "acertos_antigo": acertos["antigo"], "acertos_novo": acertos["novo"]}
    from fabrica_agentica.config import provedor

    saida = {"provedor": provedor(), "resumo": resumo, "casos": linhas}
    destino = RAIZ / "relatorio" / "etapa2" / "fase7_roteamento_entrada.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(resumo, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
