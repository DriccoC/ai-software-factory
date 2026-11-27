"""Roda o dataset `fabrica-demandas` num sistema e grava os resultados por granularidade (F6.4 a F6.6).

    LLM_PROVIDER=ollama .venv/bin/python scripts/avaliar_fabrica.py --sistema multiagente [--escopo planejamento|completo]
    LLM_PROVIDER=ollama .venv/bin/python scripts/avaliar_fabrica.py --sistema agente_unico
    ... --casos dup-pix-portal,cve-jose   (subconjunto)    --local (sem LangSmith)    --sem-juiz    --fila-anotacao 5

Com LANGSMITH_API_KEY, cada execução vira um experimento no LangSmith (dataset, traces de cada caso e o feedback de
cada avaliador); sem a chave, ou com --local, os mesmos avaliadores rodam aqui. Em qualquer caso, a saída fica em
relatorio/etapa2/fase6_avaliacao_<sistema>_<escopo>.{csv,json}, e a saída normalizada de cada caso em
fase6_saidas_<sistema>_<escopo>.jsonl. A escrita real no GitHub fica sempre desligada.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ["GITHUB_ESCRITA_REAL"] = "0"  # antes de importar a fábrica (o load_dotenv não sobrescreve)

SAIDA = RAIZ / "relatorio" / "etapa2"
BRUTAS: list[dict] = []  # saída normalizada de cada caso, gravada em fase6_saidas_<sistema>_<escopo>.jsonl


def alvo_para(sistema: str, escopo: str):
    from evals import alvos

    def alvo(inputs: dict) -> dict:
        inicio = time.perf_counter()
        try:
            return alvos.multiagente(inputs, escopo) if sistema == "multiagente" else alvos.agente_unico(inputs)
        except Exception as erro:  # o caso conta como falha, com o erro no feedback, e a avaliação segue
            return {"sistema": sistema, "escopo": escopo, "status": "erro", "erro": f"{type(erro).__name__}: {erro}"[:600],
                    "duracao_s": round(time.perf_counter() - inicio, 1)}

    alvo.__name__ = f"fabrica_{sistema}"
    return alvo


def linha(caso_id: str, categoria: str, saida: dict, notas: dict, comentarios: dict) -> dict:
    BRUTAS.append({"caso_id": caso_id, "categoria": categoria, "saida": saida, "notas": notas})
    return {"caso_id": caso_id, "categoria": categoria, "status": saida.get("status"), "tokens": saida.get("tokens"),
            "duracao_s": saida.get("duracao_s"), "intervencoes_humanas": saida.get("intervencoes_humanas"),
            "iteracoes_gerador": saida.get("iteracoes_gerador"), "trajetoria": " > ".join(saida.get("trajetoria") or saida.get("ferramentas") or []),
            "erro": saida.get("erro"), **notas, **{f"comentario_{k}": v for k, v in comentarios.items()}}


def resumir(linhas: list[dict], avaliadores) -> dict:
    import pandas as pd

    from evals.avaliadores import POR_GRANULARIDADE

    df = pd.DataFrame(linhas)
    chaves = [a.__name__ for a in avaliadores]
    medias = {k: (round(float(pd.to_numeric(df[k], errors="coerce").mean()), 3) if k in df and df[k].notna().any() else None) for k in chaves}
    n = {k: int(pd.to_numeric(df[k], errors="coerce").notna().sum()) if k in df else 0 for k in chaves}
    por_granularidade = {g: {a.__name__: {"media": medias.get(a.__name__), "casos": n.get(a.__name__)} for a in lista if a.__name__ in chaves}
                         for g, lista in POR_GRANULARIDADE.items()}
    por_categoria = {}
    for categoria, grupo in df.groupby("categoria"):
        por_categoria[categoria] = {k: round(float(pd.to_numeric(grupo[k], errors="coerce").mean()), 3)
                                    for k in chaves if k in grupo and pd.to_numeric(grupo[k], errors="coerce").notna().any()}
    num = lambda c: pd.to_numeric(df.get(c), errors="coerce")  # noqa: E731
    return {"casos": len(df), "erros": int(df["erro"].notna().sum()) if "erro" in df else 0,
            "por_granularidade": por_granularidade, "por_categoria": por_categoria,
            "custo": {"tokens_medio": round(float(num("tokens").mean()), 0) if num("tokens").notna().any() else None,
                      "tokens_total": int(num("tokens").sum()) if num("tokens").notna().any() else None,
                      "latencia_media_s": round(float(num("duracao_s").mean()), 1), "latencia_mediana_s": round(float(num("duracao_s").median()), 1),
                      "intervencoes_humanas_medias": round(float(num("intervencoes_humanas").mean()), 2)}}


def rodar_local(casos, alvo, avaliadores) -> list[dict]:
    from evals.dataset import entradas, gabarito

    linhas = []
    for i, caso in enumerate(casos, 1):
        print(f"[{i}/{len(casos)}] {caso['id']}", flush=True)
        exemplo = {"inputs": entradas(caso), "outputs": gabarito(caso)}
        saida = alvo(exemplo["inputs"])
        resultados = [a(saida, exemplo) for a in avaliadores]
        linhas.append(linha(caso["id"], caso["categoria"], saida, {r["key"]: r["score"] for r in resultados},
                            {r["key"]: r["comment"] for r in resultados if r.get("comment")}))
        print(f"      {saida.get('status')} · {saida.get('duracao_s')} s · " + ", ".join(f"{r['key']}={r['score']}" for r in resultados if r["score"] is not None), flush=True)
    return linhas


def rodar_langsmith(casos, alvo, avaliadores, prefixo: str, metadados: dict):
    from langsmith import Client, evaluate

    from evals.dataset import garantir_dataset

    client = Client()
    nome = garantir_dataset(client)
    ids = {c["id"] for c in casos}
    exemplos = [e for e in client.list_examples(dataset_name=nome) if (e.metadata or {}).get("caso_id") in ids]
    exemplos.sort(key=lambda e: [c["id"] for c in casos].index(e.metadata["caso_id"]))
    resultados = evaluate(alvo, data=exemplos, evaluators=avaliadores, experiment_prefix=prefixo, metadata=metadados, max_concurrency=1)
    linhas, runs = [], []
    for r in resultados:
        run, exemplo = r["run"], r["example"]
        avaliacoes = r["evaluation_results"]["results"]
        linhas.append(linha(exemplo.metadata.get("caso_id"), exemplo.metadata.get("categoria"), run.outputs or {},
                            {e.key: e.score for e in avaliacoes}, {e.key: e.comment for e in avaliacoes if e.comment}))
        runs.append((exemplo.metadata.get("caso_id"), exemplo.metadata.get("categoria"), run.id))
    return linhas, runs, getattr(resultados, "experiment_name", prefixo)


def fila_de_anotacao(runs: list[tuple], quantidade: int, experimento: str) -> dict:
    """Fila de anotação humana no LangSmith com casos de categorias diferentes (um por categoria, até `quantidade`)."""
    from langsmith import Client

    client = Client()
    escolhidos, vistas = [], set()
    for caso_id, categoria, run_id in runs:
        if categoria not in vistas and len(escolhidos) < quantidade:
            escolhidos.append((caso_id, run_id))
            vistas.add(categoria)
    nome = "fabrica-revisao-humana"
    filas = list(client.list_annotation_queues(name=nome))
    fila = filas[0] if filas else client.create_annotation_queue(
        name=nome, description=("Revisão humana de demandas da fábrica (F6.5). Para cada caso, dê a nota de 0 a 1 em 'aderencia_humana' "
                                "(o plano resolve a demanda?) e em 'trajetoria_humana' (os agentes certos, na ordem certa?), e comente."))
    client.add_runs_to_annotation_queue(fila.id, run_ids=[r for _, r in escolhidos])
    return {"fila": nome, "id": str(fila.id), "experimento": experimento, "casos": [c for c, _ in escolhidos]}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sistema", choices=["multiagente", "agente_unico"], required=True)
    parser.add_argument("--escopo", choices=["planejamento", "completo"], default="planejamento")
    parser.add_argument("--casos", default="", help="ids separados por vírgula (padrão: todos)")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--sem-juiz", action="store_true", help="só os avaliadores heurísticos e de trajetória")
    parser.add_argument("--fila-anotacao", type=int, default=0)
    parser.add_argument("--rotulo", default="", help="sufixo do experimento e dos arquivos (ex.: pos-correcao-triagem)")
    args = parser.parse_args()

    from evals import avaliadores as av
    from evals.dataset import CASOS
    from fabrica_agentica.config import provedor

    casos = [c for c in CASOS if not args.casos or c["id"] in args.casos.split(",")]
    lista = av.SEM_JUIZ if args.sem_juiz else av.TODOS
    alvo = alvo_para(args.sistema, args.escopo)
    metadados = {"sistema": args.sistema, "escopo": args.escopo, "provedor": provedor(),
                 "modelo": os.getenv("OLLAMA_MODEL", "qwen2.5:14b") if provedor() == "ollama" else os.getenv("ANTHROPIC_MODEL_AGENTE", "claude-sonnet-5-5"),
                 "rag_backend": os.getenv("RAG_BACKEND", "faiss"), "ferramentas": os.getenv("FABRICA_FERRAMENTAS", "direto")}
    inicio = time.time()
    extra = {}
    if args.local or not os.getenv("LANGSMITH_API_KEY"):
        linhas, experimento = rodar_local(casos, alvo, lista), None
    else:
        prefixo = f"fabrica-{args.sistema}-{args.escopo}" + (f"-{args.rotulo}" if args.rotulo else "")
        linhas, runs, experimento = rodar_langsmith(casos, alvo, lista, prefixo, metadados | ({"rotulo": args.rotulo} if args.rotulo else {}))
        if args.fila_anotacao:
            extra["fila_anotacao"] = fila_de_anotacao(runs, args.fila_anotacao, experimento)

    import pandas as pd

    SAIDA.mkdir(parents=True, exist_ok=True)
    base = SAIDA / f"fase6_avaliacao_{args.sistema}_{args.escopo}"
    if args.rotulo:
        base = base.with_name(f"{base.name}_{args.rotulo}")
    elif args.casos:
        base = base.with_name(base.name + "_parcial")
    pd.DataFrame(linhas).to_csv(base.with_suffix(".csv"), index=False)
    resumo = {"gerado_em": datetime.now().strftime("%Y-%m-%d %H:%M"), **metadados, "experimento_langsmith": experimento,
              "minutos": round((time.time() - inicio) / 60, 1), **resumir(linhas, lista), **extra}
    base.with_suffix(".json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
    brutas = base.with_name(base.name.replace("fase6_avaliacao_", "fase6_saidas_")).with_suffix(".jsonl")
    brutas.write_text("".join(json.dumps(b, ensure_ascii=False, default=str) + "\n" for b in BRUTAS), encoding="utf-8")
    print(json.dumps({k: resumo[k] for k in ("experimento_langsmith", "minutos", "casos", "erros", "por_granularidade", "custo")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
