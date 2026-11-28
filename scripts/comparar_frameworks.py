"""Relatório da comparação de frameworks (F7.6): a célula de qualidade em LangGraph e em CrewAI.

Junta as medições (relatorio/etapa2/fase7_{langgraph,crewai}_<variante>.json) e conta as linhas de código de cada
implementação: linhas não vazias, sem comentários e sem docstrings.

- **LangGraph:** o coordenador genérico (`agentes/base/coordenador.py`, que também serve à célula de planejamento) e
  o `lider_engenharia`.
- **CrewAI:** `comparacao/crewai_celula.py`. Os esquemas de saída aparecem contados à parte, porque no CrewAI eles
  estão duplicados (o ambiente é separado), enquanto no LangGraph ficam nos módulos dos especialistas e servem às duas
  versões da fábrica.

O consenso (grafo/consenso.py), os prompts, as ferramentas e as conferências determinísticas são os mesmos nas duas
implementações e não entram na conta.

As medições do LangGraph antes da proteção contra chamada repetida (achado da própria F7.6) ficam em
`fase7_langgraph_<variante>_sem_protecao.json`. A contagem de chamadas e tokens pelo log do servidor do Ollama, que vale
igual para os dois frameworks, fica em `fase7_frameworks_ollama[_sem_protecao].json`.

Uso:  .venv/bin/python scripts/comparar_frameworks.py      Saída: relatorio/etapa2/fase7_frameworks.json
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA = RAIZ / "relatorio" / "etapa2"


def linhas_de_codigo(caminho: Path, ignorar_classes: tuple[str, ...] = ()) -> int:
    fonte = caminho.read_text(encoding="utf-8")
    arvore = ast.parse(fonte)
    docstrings = set()
    ignoradas = set()
    for no in ast.walk(arvore):
        if isinstance(no, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and no.body:
            primeiro = no.body[0]
            if isinstance(primeiro, ast.Expr) and isinstance(getattr(primeiro, "value", None), ast.Constant) and isinstance(primeiro.value.value, str):
                docstrings.update(range(primeiro.lineno, primeiro.end_lineno + 1))
        if isinstance(no, ast.ClassDef) and no.name in ignorar_classes:
            ignoradas.update(range(no.lineno, no.end_lineno + 1))
    total = 0
    for i, linha in enumerate(fonte.splitlines(), start=1):
        texto = linha.strip()
        if texto and not texto.startswith("#") and i not in docstrings and i not in ignoradas:
            total += 1
    return total


def main() -> dict:
    esquemas = ("Achado", "ParecerRevisao", "FalhaTeste", "ParecerQA", "AchadoSeguranca", "ParecerSeguranca")
    crewai = RAIZ / "comparacao" / "crewai_celula.py"
    loc = {
        "langgraph": {"coordenador_generico": linhas_de_codigo(RAIZ / "fabrica_agentica" / "agentes" / "base" / "coordenador.py"),
                      "lider_engenharia": linhas_de_codigo(RAIZ / "fabrica_agentica" / "agentes" / "lider_engenharia" / "agente.py"),
                      "agent_tool": linhas_de_codigo(RAIZ / "fabrica_agentica" / "agentes" / "base" / "agent_tool.py")},
        "crewai": {"celula": linhas_de_codigo(crewai, ignorar_classes=esquemas), "esquemas_duplicados": linhas_de_codigo(crewai) - linhas_de_codigo(crewai, ignorar_classes=esquemas),
                   "ponte_para_as_ferramentas": linhas_de_codigo(RAIZ / "scripts" / "ponte_celula.py")},
    }
    medicoes = {}
    for framework in ("langgraph", "crewai"):
        for variante in ("com_defeito", "limpa", "com_defeito_sem_protecao", "limpa_sem_protecao"):
            arquivo = PASTA / f"fase7_{framework}_{variante}.json"
            if arquivo.exists():
                medicoes.setdefault(framework, {})[variante] = json.loads(arquivo.read_text(encoding="utf-8"))
    ollama = {nome: json.loads((PASTA / f"{nome}.json").read_text(encoding="utf-8"))["execucoes"]
              for nome in ("fase7_frameworks_ollama_sem_protecao", "fase7_frameworks_ollama") if (PASTA / f"{nome}.json").exists()}
    saida = {"linhas_de_codigo": loc, "medicoes": medicoes, "ollama": ollama}
    (PASTA / "fase7_frameworks.json").write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(saida, ensure_ascii=False, indent=1))
    return saida


if __name__ == "__main__":
    main()
