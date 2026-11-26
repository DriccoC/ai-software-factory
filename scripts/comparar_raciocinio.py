"""F1.5: compara as arquiteturas de raciocínio do Tech Lead nas mesmas demandas.

- ReAct no StateGraph (ToolNode + tools_condition);
- ReAct com a primeira rodada de ferramentas fixa (só nas demandas de planejamento);
- Plan-and-Execute (planejar -> executar_passo -> replanejar).

Métricas por execução: corretude (ferramentas esperadas usadas e fato esperado na resposta), latência,
chamadas ao modelo, chamadas de ferramenta e tokens. Os fatos esperados saem das próprias ferramentas
(determinísticas), não são escritos à mão.

Uso:
    .venv/bin/python scripts/comparar_raciocinio.py            # Claude (usa a chave do .env)
    LLM_PROVIDER=demo .venv/bin/python scripts/comparar_raciocinio.py   # sem custo, só para testar o script
Saída: relatorio/etapa2/bloco1_comparacao.json e .md
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("LANGSMITH_PROJECT", "ai-software-factory")

from langchain_core.callbacks import BaseCallbackHandler  # noqa: E402

from fabrica_agentica.agentes.tech_lead.grafo import TechLeadGrafo, abrir_checkpointer  # noqa: E402
from fabrica_agentica.agentes.tech_lead.plan_execute import responder as plan_execute  # noqa: E402
from fabrica_agentica.config import provedor  # noqa: E402
from fabrica_agentica.demo import roteiro  # noqa: E402
from fabrica_agentica.ferramentas import catalogo, sql  # noqa: E402

SAIDA = RAIZ / "relatorio" / "etapa2"


class Contador(BaseCallbackHandler):
    """Conta chamadas ao modelo e soma os tokens informados pelo provedor."""

    def __init__(self) -> None:
        self.chamadas = 0
        self.tokens = 0

    def on_chat_model_start(self, *args, **kwargs) -> None:
        self.chamadas += 1

    def on_llm_end(self, response, **kwargs) -> None:
        for geracoes in response.generations:
            for g in geracoes:
                uso = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                self.tokens += int(uso.get("total_tokens") or 0)


def _numero(texto: str) -> str:
    return str(texto)


def casos() -> list[dict]:
    """10 demandas com ferramentas esperadas e um fato verificável tirado das próprias ferramentas."""
    cap = json.loads(catalogo.calcular_capacidade_sprint.invoke({"projeto": "Portal", "numero_sprint": 13}))
    sem_bruno = json.loads(catalogo.calcular_capacidade_sprint.invoke({"projeto": "Portal", "numero_sprint": 13, "remover_integrantes": ["Bruno"]}))
    vulns = json.loads(catalogo.consultar_vulnerabilidades.invoke({"pacote": "authlib", "versao": "1.3.0"}))
    with sql.conexao_leitura() as conn:
        andamento = conn.execute(
            "SELECT COUNT(*) FROM historias h JOIN projetos p USING (projeto_id) WHERE p.nome='PagaFacil' AND h.status='em_andamento'"
        ).fetchone()[0]
    return [
        {"id": "capacidade", "demanda": "Qual o saldo de pontos da sprint 13 do Portal?", "esperadas": ["calcular_capacidade_sprint"], "fato": str(cap["saldo_disponivel"])},
        {"id": "simulacao", "demanda": "Se tirarmos o Bruno da sprint 13 do Portal, quantos pontos ainda sobram?", "esperadas": ["calcular_capacidade_sprint"], "fato": str(sem_bruno["saldo_disponivel"])},
        {"id": "vulnerabilidade", "demanda": "A authlib 1.3.0 é segura para usar no Portal?", "esperadas": ["consultar_vulnerabilidades"], "fato": str(vulns["maior_cvss"]).replace(".", "[.,]")},
        {"id": "defasagem", "demanda": "Estamos usando fastapi 0.110.0. Estamos defasados em relação à versão mais recente?", "esperadas": ["consultar_pypi", "comparar_versoes"], "fato": None},
        {"id": "norma", "demanda": "Posso fazer deploy direto na main sem pull request?", "esperadas": ["buscar_manual_engenharia"], "fato": "(pull request|PR|revis)"},
        {"id": "backlog_sql", "demanda": "Quantas histórias estão em andamento no projeto PagaFacil?", "esperadas": ["consultar_backlog_sql"], "fato": rf"\b{andamento}\b"},
        {"id": "issues", "demanda": "Já existe alguma issue sobre login com Google?", "esperadas": ["buscar_issues_github"], "fato": None},
        {"id": "feriados", "demanda": "Quais feriados nacionais caem em dezembro de 2026?", "esperadas": ["consultar_feriados"], "fato": "25"},
        {"id": "planejar_login", "demanda": "Quero login com Google no projeto Portal usando authlib.", "esperadas": ["calcular_capacidade_sprint", "decompor_demanda"], "fato": None, "planejamento": True},
        {"id": "planejar_pdf", "demanda": "Precisamos exportar relatórios de vistoria em PDF no projeto AppCampo.", "esperadas": ["calcular_capacidade_sprint", "decompor_demanda"], "fato": None, "planejamento": True},
    ]


def avaliar(caso: dict, resposta: str, ferramentas: list[str]) -> dict:
    cobertura = sum(f in ferramentas for f in caso["esperadas"]) / len(caso["esperadas"])
    fato_ok = True if not caso["fato"] else bool(re.search(caso["fato"], resposta or "", re.I))
    return {"cobertura_ferramentas": round(cobertura, 2), "fato_ok": fato_ok, "correto": cobertura == 1 and fato_ok and bool(resposta)}


def rodar_react(caso: dict, fixa: bool, pasta: Path) -> dict:
    agente = TechLeadGrafo(checkpointer=abrir_checkpointer(pasta / f"cp-{uuid.uuid4().hex[:6]}.db"), primeira_chamada_fixa=fixa)
    contador = Contador()
    kwargs = {}
    if caso.get("planejamento"):
        kwargs = {"intencao": "planejar_demanda", "entidades": {"projeto": roteiro.extrair_projeto(caso["demanda"])}}
    inicio = time.perf_counter()
    r = agente.invocar(caso["demanda"], f"cmp-{caso['id']}", callbacks=[contador], **kwargs)
    return {"resposta": r["resposta"], "ferramentas": [p["ferramenta"] for p in r["passos"]],
            "duracao_s": round(time.perf_counter() - inicio, 2), "chamadas_llm": contador.chamadas, "tokens": contador.tokens}


def rodar_plan_execute(caso: dict) -> dict:
    contador = Contador()
    inicio = time.perf_counter()
    r = plan_execute(caso["demanda"], callbacks=[contador])
    return {"resposta": r["resposta"], "ferramentas": [p["ferramenta"] for p in r["passos"]], "plano": r["plano_executado"],
            "duracao_s": round(time.perf_counter() - inicio, 2), "chamadas_llm": contador.chamadas, "tokens": contador.tokens}


def _agregado(linhas: list[dict]) -> dict:
    n = len(linhas) or 1
    return {
        "execucoes": len(linhas),
        "corretas": sum(l["correto"] for l in linhas),
        "latencia_media_s": round(sum(l["duracao_s"] for l in linhas) / n, 1),
        "chamadas_llm_media": round(sum(l["chamadas_llm"] for l in linhas) / n, 1),
        "ferramentas_media": round(sum(len(l["ferramentas"]) for l in linhas) / n, 1),
        "tokens_medio": round(sum(l["tokens"] for l in linhas) / n),
    }


def main() -> None:
    SAIDA.mkdir(parents=True, exist_ok=True)
    resultados: list[dict] = []
    with tempfile.TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        for caso in casos():
            variantes = [("react", lambda c=caso: rodar_react(c, False, pasta)), ("plan_execute", lambda c=caso: rodar_plan_execute(c))]
            if caso.get("planejamento"):
                variantes.insert(1, ("react_primeira_fixa", lambda c=caso: rodar_react(c, True, pasta)))
            for nome, rodar in variantes:
                try:
                    saida = rodar()
                    linha = {"caso": caso["id"], "arquitetura": nome, **saida, **avaliar(caso, saida["resposta"], saida["ferramentas"])}
                except Exception as erro:  # registra a falha em vez de abortar a comparação
                    linha = {"caso": caso["id"], "arquitetura": nome, "erro": repr(erro)[:300], "resposta": "", "ferramentas": [],
                             "duracao_s": 0, "chamadas_llm": 0, "tokens": 0, "cobertura_ferramentas": 0, "fato_ok": False, "correto": False}
                resultados.append(linha)
                print(f"{caso['id']:16} {nome:20} correto={linha['correto']!s:5} {linha['duracao_s']:6}s llm={linha['chamadas_llm']} "
                      f"ferr={len(linha['ferramentas'])} tok={linha['tokens']}", flush=True)

    por_arquitetura = {a: _agregado([l for l in resultados if l["arquitetura"] == a]) for a in ("react", "react_primeira_fixa", "plan_execute")}
    planejamento = {a: _agregado([l for l in resultados if l["arquitetura"] == a and l["caso"].startswith("planejar")])
                    for a in ("react", "react_primeira_fixa", "plan_execute")}
    relatorio = {"provedor": provedor(), "gerado_em": time.strftime("%Y-%m-%d %H:%M"), "por_arquitetura": por_arquitetura,
                 "so_planejamento": planejamento, "execucoes": resultados}
    (SAIDA / "bloco1_comparacao.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")

    linhas_md = ["| Arquitetura | Corretas | Latência média (s) | Chamadas ao modelo | Ferramentas | Tokens médios |", "|---|---|---|---|---|---|"]
    for a, ag in por_arquitetura.items():
        linhas_md.append(f"| {a} | {ag['corretas']}/{ag['execucoes']} | {ag['latencia_media_s']} | {ag['chamadas_llm_media']} | {ag['ferramentas_media']} | {ag['tokens_medio']} |")
    linhas_md += ["", "Só as 2 demandas de planejamento:", "", linhas_md[0], linhas_md[1]]
    for a, ag in planejamento.items():
        linhas_md.append(f"| {a} | {ag['corretas']}/{ag['execucoes']} | {ag['latencia_media_s']} | {ag['chamadas_llm_media']} | {ag['ferramentas_media']} | {ag['tokens_medio']} |")
    (SAIDA / "bloco1_comparacao.md").write_text(f"# Bloco 1: comparação das arquiteturas (provedor: {provedor()})\n\n" + "\n".join(linhas_md) + "\n", encoding="utf-8")
    print("\n".join(linhas_md))


if __name__ == "__main__":
    main()
