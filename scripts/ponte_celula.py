"""Ponte entre a célula em CrewAI (ambiente .venv-crewai) e as ferramentas da fábrica (ambiente do projeto), F7.6.

O CrewAI roda num ambiente separado, para não mexer nas versões do LangChain e do LangGraph do projeto. Para a
comparação ser justa, as duas implementações da célula de qualidade precisam usar as **mesmas** ferramentas e as
**mesmas** conferências determinísticas (lint, testes no sandbox Docker, SAST, segredos e dependências). O CrewAI chama
este script por subprocesso, e ele executa as ferramentas e conferências da própria fábrica.

    ponte_celula.py prompts                       -> {agente: prompt de sistema}
    ponte_celula.py ferramenta <nome> '<kwargs>'  -> o texto que a ferramenta devolve
    ponte_celula.py conferir <agente> '<parecer>' -> o parecer depois da conferência determinística do agente
    ponte_celula.py consenso '<pareceres>' <iteracao> -> o consenso ponderado (grafo/consenso.py)

A tarefa (demanda_id e entradas, como no A2A) vem da variável FABRICA_TAREFA, em JSON.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("FABRICA_FERRAMENTAS", "local")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")  # o mesmo RAG (Supabase) e as mesmas chaves que o lado LangGraph usa


def _ferramentas() -> dict:
    from fabrica_agentica.agentes.seguranca.agente import classificar_cvss
    from fabrica_agentica.ferramentas import catalogo, qualidade
    from fabrica_agentica.ferramentas import repositorio as repo

    lista = [repo.diff_da_branch, repo.listar_arquivos_workspace, repo.ler_arquivo_workspace, repo.analisar_lint_workspace,
             qualidade.escrever_teste_qa, qualidade.executar_testes_sandbox, qualidade.analisar_sast_workspace,
             qualidade.procurar_segredos_workspace, qualidade.verificar_dependencias_workspace, classificar_cvss, catalogo.buscar_manual_engenharia]
    return {f.name: f for f in lista}


def ferramenta(nome: str, kwargs: dict, tarefa: dict) -> str:
    f = _ferramentas()[nome]
    if "tarefa" in (f.args_schema.model_fields if f.args_schema else {}) or "tarefa" in getattr(f.func, "__code__", type("x", (), {"co_varnames": ()})).co_varnames:
        return str(f.func(**kwargs, tarefa=tarefa))
    return str(f.invoke(kwargs))


def conferir(agente: str, parecer: dict, tarefa: dict) -> dict:
    from fabrica_agentica.agentes.qa.agente import executar_e_conferir
    from fabrica_agentica.agentes.revisor.agente import conferir_lint
    from fabrica_agentica.agentes.seguranca.agente import conferir_seguranca

    funcao = {"revisor": conferir_lint, "qa": executar_e_conferir, "seguranca": conferir_seguranca}[agente]
    return funcao({"tarefa": tarefa, "resultado": parecer, "messages": []})["resultado"]


def prompts() -> dict:
    from fabrica_agentica.agentes.qa import agente as qa
    from fabrica_agentica.agentes.revisor import agente as revisor
    from fabrica_agentica.agentes.seguranca import agente as seguranca

    return {"revisor": revisor.SISTEMA, "qa": qa.SISTEMA, "seguranca": seguranca.SISTEMA}


def main() -> None:
    tarefa = json.loads(os.getenv("FABRICA_TAREFA") or "{}")
    comando = sys.argv[1]
    if comando == "prompts":
        print(json.dumps(prompts(), ensure_ascii=False))
    elif comando == "ferramenta":
        print(ferramenta(sys.argv[2], json.loads(sys.argv[3] if len(sys.argv) > 3 else "{}"), tarefa))
    elif comando == "conferir":
        print(json.dumps(conferir(sys.argv[2], json.loads(sys.argv[3]), tarefa), ensure_ascii=False, default=str))
    elif comando == "consenso":
        from fabrica_agentica.grafo.consenso import calcular_consenso

        print(json.dumps(calcular_consenso(json.loads(sys.argv[2]), int(sys.argv[3])), ensure_ascii=False))
    else:
        raise SystemExit(f"comando desconhecido: {comando}")


if __name__ == "__main__":
    main()
