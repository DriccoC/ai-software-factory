"""Migra o RAG para o Supabase com PGVector (F6.2) e confere a migração contra o FAISS.

1. Manual de Engenharia: os MESMOS chunks do índice FAISS (mesmo divisor, mesmos ids CHK_xxx), regravados na tabela
   manual_engenharia. A migração não muda o conteúdo recuperado, só onde ele mora.
2. Código do sandbox: funções, classes e cabeçalhos de módulo da main do espelho (ferramentas/codigo.py), na tabela
   codigo_sandbox. Rodar de novo depois de um merge na main atualiza a coleção (os trechos que sumiram são apagados).
3. Paridade: as mesmas consultas nos dois backends; compara os chunks recuperados (top-k) e as distâncias.

Pré-requisito: `supabase start` na raiz do projeto (a migração em supabase/migrations cria tabelas e funções).
Uso:  .venv/bin/python scripts/indexar_supabase.py [--so-paridade]
Saída: relatorio/etapa2/fase6_supabase_paridade.json
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from fabrica_agentica.ferramentas import codigo, vetores  # noqa: E402

CONSULTAS_PARIDADE = [
    ("posso commitar direto no master?", None),
    ("quantos revisores precisa um pull request", None),
    ("janela de congelamento de deploy sexta-feira", None),
    ("autenticação multifator para pagamento", None),
    ("dependência com vulnerabilidade CVSS alta bloqueia adoção", "MAN-04"),
    ("cálculo da capacidade da sprint com férias e feriados", "MAN-06"),
    ("formato de uma ADR: contexto, decisão e consequências", "MAN-07"),
    ("definição de pronto: testes e revisão", "MAN-01"),
    ("política de home office", None),
    ("padrão de nomes de branch e mensagens de commit", None),
]
CONSULTAS_CODIGO = ["criar uma cobrança e validar o valor", "repositório em memória das cobranças", "rota que marca a cobrança como paga",
                    "modelo Pydantic da cobrança", "testes da API de pagamentos"]


def chunks_do_manual():
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    sys.path.insert(0, str(RAIZ / "scripts"))
    from construir_indice import SOBREPOSICAO, TAMANHO_CHUNK, carregar_documentos

    divisor = RecursiveCharacterTextSplitter(chunk_size=TAMANHO_CHUNK, chunk_overlap=SOBREPOSICAO, separators=["\n\n", "\n", ". ", " ", ""])
    chunks = divisor.split_documents(carregar_documentos())
    for i, chunk in enumerate(chunks):
        chunk.metadata["chunk_id"] = f"CHK_{i:03d}"
    return chunks


def indexar() -> dict:
    inicio = time.perf_counter()
    manual = chunks_do_manual()
    catalogo_faiss = {c["chunk_id"]: c["inicio"] for c in json.loads((RAIZ / "dados" / "indice_faiss" / "catalogo.json").read_text(encoding="utf-8"))}
    divergentes = [c.metadata["chunk_id"] for c in manual if catalogo_faiss.get(c.metadata["chunk_id"]) != c.page_content[:90]]
    if divergentes or len(manual) != len(catalogo_faiss):
        raise SystemExit(f"Os chunks não batem com o índice FAISS ({len(manual)} x {len(catalogo_faiss)}; divergentes: {divergentes[:5]}). "
                         "Reconstrua o FAISS antes de migrar.")
    n_manual = vetores.gravar("manual_engenharia", manual, [c.metadata["chunk_id"] for c in manual], substituir=True)
    trechos = codigo.trechos_do_repositorio()
    n_codigo = vetores.gravar("codigo_sandbox", trechos, [t.metadata["id"] for t in trechos], substituir=True)
    return {"manual_engenharia": n_manual, "codigo_sandbox": n_codigo, "commit_sandbox": codigo.commit_main(),
            "segundos": round(time.perf_counter() - inicio, 1)}


def paridade(k: int = 4) -> dict:
    from fabrica_agentica.ferramentas import rag

    linhas = []
    for consulta, documento in CONSULTAS_PARIDADE:
        os.environ["RAG_BACKEND"] = "faiss"
        t0 = time.perf_counter()
        faiss = rag.buscar(consulta, k=k, documento=documento)
        t_faiss = time.perf_counter() - t0
        os.environ["RAG_BACKEND"] = "supabase"
        t0 = time.perf_counter()
        supa = rag.buscar(consulta, k=k, documento=documento)
        t_supa = time.perf_counter() - t0
        ids_f, ids_s = [r["chunk_id"] for r in faiss], [r["chunk_id"] for r in supa]
        dif = [abs(a["distancia_l2"] - b["distancia_l2"]) for a, b in zip(faiss, supa) if a["chunk_id"] == b["chunk_id"]]
        linhas.append({"consulta": consulta, "documento": documento, "top_faiss": ids_f, "top_supabase": ids_s,
                       "mesmo_top1": ids_f[:1] == ids_s[:1], "sobreposicao_topk": len(set(ids_f) & set(ids_s)) / max(len(ids_f), 1),
                       "mesma_ordem": ids_f == ids_s, "maior_dif_distancia": round(max(dif), 4) if dif else None,
                       "faixa_top1": [faiss[0]["similaridade"] if faiss else None, supa[0]["similaridade"] if supa else None],
                       "ms_faiss": round(t_faiss * 1000, 1), "ms_supabase": round(t_supa * 1000, 1)})
    codigo_achados = []
    for consulta in CONSULTAS_CODIGO:
        os.environ["RAG_BACKEND"] = "supabase"
        achados = codigo.buscar(consulta, k=3)
        codigo_achados.append({"consulta": consulta, "achados": [f"{a['arquivo']}::{a['simbolo']} ({a['distancia_l2']})" for a in achados]})
    resumo = {"consultas": len(linhas), "mesmo_top1": sum(x["mesmo_top1"] for x in linhas), "mesma_ordem": sum(x["mesma_ordem"] for x in linhas),
              "sobreposicao_media_topk": round(sum(x["sobreposicao_topk"] for x in linhas) / len(linhas), 3),
              "maior_dif_distancia": max((x["maior_dif_distancia"] or 0) for x in linhas)}
    return {"resumo": resumo, "manual": linhas, "codigo": codigo_achados}


def main() -> None:
    saida = {"indexacao": None if "--so-paridade" in sys.argv else indexar()}
    saida["contagem"] = {c: vetores.contar(c) for c in vetores.COLECOES}
    saida["paridade"] = paridade()
    destino = RAIZ / "relatorio" / "etapa2" / "fase6_supabase_paridade.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in saida.items() if k != "paridade"} | {"paridade": saida["paridade"]["resumo"]}, ensure_ascii=False, indent=1))
    for linha in saida["paridade"]["codigo"]:
        print(" ", linha["consulta"], "->", linha["achados"][0] if linha["achados"] else "-")


if __name__ == "__main__":
    main()
