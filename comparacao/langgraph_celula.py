"""Célula de qualidade em LangGraph (F7.6): a célula de Engenharia da versão hierárquica sobre o commit da entrada comum.

Roda o próprio `lider_engenharia` (agentes/lider_engenharia) pelo transporte local com o watchdog, a partir do código
já pronto (`codigo` nas entradas) e com limite de uma iteração. Assim a célula vai direto ao portão de qualidade:
Revisor, QA e Segurança em paralelo (Send), consenso ponderado e, se o consenso não aprovar, o escalonamento
(interrupt), que é onde a medição para.

Uso:  LLM_PROVIDER=ollama .venv/bin/python comparacao/langgraph_celula.py [limpa|com_defeito]
Saída: relatorio/etapa2/fase7_langgraph_<variante>.json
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


def main() -> dict:
    from langgraph.checkpoint.memory import InMemorySaver

    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import TarefaA2A
    from fabrica_agentica.grafo.estado import ler_quadro

    variante = sys.argv[1] if len(sys.argv) > 1 else "com_defeito"
    entrada = json.loads((RAIZ / "relatorio" / "etapa2" / "fase7_celula_entradas.json").read_text(encoding="utf-8"))[variante]
    transporte = TransporteLocal(checkpointer=InMemorySaver())
    entradas = {**entrada["entradas"], "limite_iteracoes": 1}
    tarefa = TarefaA2A(demanda_id=entrada["demanda_id"], skill="entregar_codigo_aprovado", entradas=entradas)
    inicio = time.perf_counter()
    resposta = transporte.enviar("lider_engenharia", f"Skill entregar_codigo_aprovado. Demanda: {entradas['demanda']['texto']}", tarefa)
    duracao = round(time.perf_counter() - inicio, 1)
    grafo = transporte._grafo("lider_engenharia")
    estado = grafo.get_state(TransporteLocal._config("lider_engenharia", resposta.context_id, None, tarefa)).values
    quadro = ler_quadro(estado.get("quadro"))
    consenso = quadro.consenso or {}
    custos = [c for c in quadro.custos if c.get("agente") in ("revisor", "qa", "seguranca")]
    tempos = {c["agente"]: c.get("duracao_s") for c in custos}
    saida = {"framework": "langgraph", "variante": variante, "esperado": entrada["esperado"], "decisao": consenso.get("decisao"),
             "placar": consenso.get("placar"), "portoes": consenso.get("portoes_objetivos"),
             "votos": {a: {"aprovado": p.get("aprovado"), "confianca": p.get("confianca")} for a, p in quadro.pareceres.items()},
             "duracao_s": duracao, "tokens": sum(int(c.get("tokens") or 0) for c in custos),
             "tokens_por_agente": {c["agente"]: c.get("tokens") for c in custos}, "duracao_por_agente_s": tempos,
             "estado_da_celula": resposta.estado, "escalonou": (resposta.pedido or {}).get("tipo") == "escalonamento",
             "revisores_em_paralelo": True}  # Send do LangGraph; com o Ollama de um slot, as chamadas ao modelo se alternam
    destino = RAIZ / "relatorio" / "etapa2" / f"fase7_langgraph_{variante}.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps(saida, ensure_ascii=False, indent=1, default=str))
    return saida


if __name__ == "__main__":
    main()
