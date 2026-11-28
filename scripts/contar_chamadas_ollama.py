"""Chamadas ao modelo e tokens de cada execução, pelo log do servidor do Ollama (F7.6).

Cada framework conta tokens do seu jeito: o lado LangGraph soma o `usage_metadata` que o Ollama devolve, e o CrewAI
estima por caracteres/4 quando o provedor não informa. O log do servidor vale igual para os dois. Para cada pedido de
chat (`/api/chat` do LangGraph, `/v1/chat/completions` do CrewAI) ele registra o tamanho do prompt (`task.n_tokens`),
o total ao terminar (`stop processing: n_tokens`) e se o prompt foi truncado pela janela de contexto.

Uso:  python scripts/contar_chamadas_ollama.py 2026/11/27 langgraph_com_defeito=23:03:00-23:25:58 crewai_com_defeito=23:25:58-23:28:29 ...
      [--log ~/.ollama/logs/server.log] [--saida relatorio/etapa2/fase7_frameworks_ollama.json]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PROMPT = re.compile(r"new prompt.*task\.n_tokens = (\d+)")
FIM = re.compile(r"stop processing: n_tokens = (\d+), truncated = (\d)")
PEDIDO = re.compile(r"\[GIN\] (\d{4}/\d\d/\d\d) - (\d\d:\d\d:\d\d) \|.*\"(/api/chat|/v1/chat/completions)\"")


def contar(linhas: list[str], dia: str, janelas: dict[str, tuple[str, str]]) -> dict:
    execucoes = {nome: {"chamadas_ao_modelo": 0, "tokens_de_prompt": 0, "maior_prompt": 0, "tokens_gerados": 0, "prompts_truncados": 0}
                 for nome in janelas}
    pendentes: list[tuple] = []
    for linha in linhas:
        if m := PROMPT.search(linha):
            pendentes.append(("prompt", int(m.group(1))))
        elif m := FIM.search(linha):
            pendentes.append(("fim", int(m.group(1)), int(m.group(2))))
        elif m := PEDIDO.search(linha):
            # a linha do GIN sai quando o pedido termina: os eventos pendentes são deste pedido
            data, hora = m.group(1), m.group(2)
            nome = next((n for n, (ini, fim) in janelas.items() if data == dia and ini <= hora <= fim), None)
            if nome:
                e, prompt = execucoes[nome], None
                e["chamadas_ao_modelo"] += 1
                for evento in pendentes:
                    if evento[0] == "prompt":
                        prompt = evento[1]
                        e["tokens_de_prompt"] += prompt
                        e["maior_prompt"] = max(e["maior_prompt"], prompt)
                    elif prompt is not None:
                        e["tokens_gerados"] += evento[1] - prompt
                        e["prompts_truncados"] += evento[2]
            pendentes = []
    return execucoes


def main() -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("dia", help="data no formato do log do Ollama, ex.: 2026/11/27")
    parser.add_argument("janelas", nargs="+", help="nome=HH:MM:SS-HH:MM:SS (hora do fim de cada pedido)")
    parser.add_argument("--log", default=str(Path.home() / ".ollama" / "logs" / "server.log"))
    parser.add_argument("--saida", default=str(RAIZ / "relatorio" / "etapa2" / "fase7_frameworks_ollama.json"))
    args = parser.parse_args()
    janelas = {nome: tuple(intervalo.split("-")) for nome, intervalo in (j.split("=") for j in args.janelas)}
    linhas = Path(args.log).read_text(encoding="utf-8", errors="replace").splitlines()
    saida = {"fonte": f"log do servidor do Ollama, {args.dia}", "janelas": {n: list(j) for n, j in janelas.items()},
             "execucoes": contar(linhas, args.dia, janelas)}
    Path(args.saida).write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(saida, ensure_ascii=False, indent=1))
    return saida


if __name__ == "__main__":
    main()
