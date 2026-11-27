"""Fase 6: vector store de produção (Supabase + PGVector) e RAG do código do sandbox.

Os testes de integração com o Supabase rodam só com ele de pé (`supabase start`); sem ele, são pulados.
"""

import pytest

from fabrica_agentica.ferramentas import codigo, vetores


def test_backend_padrao_e_o_faiss_local():
    assert vetores.backend() == "faiss"  # conftest: os testes não dependem do Docker


def test_distancia_do_pgvector_na_escala_do_faiss():
    assert vetores.distancia_l2(1.0) == 0.0  # idêntico
    assert vetores.distancia_l2(0.0) == 2.0  # ortogonal
    assert vetores.distancia_l2(0.6) == 0.8  # fronteira da faixa "alta" do rag.py


def test_trechos_do_codigo_por_funcao_e_classe():
    fonte = '"""Módulo."""\nimport os\n\n\nclass A:\n    pass\n\n\n@decorador\ndef f(x: int) -> int:\n    return x\n'
    trechos = codigo._trechos_python("pagafacil/app/x.py", fonte)
    assert [(t.metadata["simbolo"], t.metadata["tipo"]) for t in trechos] == [("modulo", "modulo"), ("A", "classe"), ("f", "funcao")]
    assert trechos[2].metadata["linha_inicio"] == 9  # o decorador faz parte do trecho
    assert trechos[2].page_content.startswith("# pagafacil/app/x.py · funcao f")


def test_ferramenta_de_codigo_so_para_arquiteto_e_gerador():
    from fabrica_agentica.grafo.guardrails import FERRAMENTAS_PERMITIDAS

    com = {a for a, permitidas in FERRAMENTAS_PERMITIDAS.items() if "buscar_codigo_sandbox" in permitidas}
    assert com == {"arquiteto", "gerador"}


def test_supabase_fora_do_ar_cai_no_faiss_com_aviso(monkeypatch):
    from fabrica_agentica.ferramentas import rag

    monkeypatch.setenv("RAG_BACKEND", "supabase")
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://ninguem:x@127.0.0.1:1/nada")
    resultados = rag.buscar("posso commitar direto no master?", k=2)
    assert resultados and resultados[0]["backend"].startswith("faiss (fallback")


def _supabase_de_pe() -> bool:
    try:
        vetores.url_banco()
        return vetores.contar("manual_engenharia") > 0
    except Exception:
        return False


@pytest.mark.skipif(not _supabase_de_pe(), reason="Supabase local fora do ar ou não indexado (scripts/indexar_supabase.py)")
def test_supabase_devolve_os_mesmos_trechos_do_faiss(monkeypatch):
    from fabrica_agentica.ferramentas import rag

    consulta = "quem precisa revisar meu PR?"
    monkeypatch.setenv("RAG_BACKEND", "faiss")
    faiss = [r["chunk_id"] for r in rag.buscar(consulta, k=4)]
    monkeypatch.setenv("RAG_BACKEND", "supabase")
    supabase = rag.buscar(consulta, k=4)
    assert [r["chunk_id"] for r in supabase] == faiss and supabase[0]["backend"] == "supabase"


@pytest.mark.skipif(not _supabase_de_pe(), reason="Supabase local fora do ar ou não indexado")
def test_busca_roda_com_papel_anon_sem_escrita():
    import psycopg

    with vetores.conectar() as conexao:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conexao.transaction():
                conexao.execute("set local role anon")
                conexao.execute("delete from public.manual_engenharia")
