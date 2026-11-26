"""Fase 5 da etapa 2: memória de longo prazo no Store (compartilhada e privada), entre demandas."""

from tests.test_fase2_fabrica import DEMANDA_PAGAFACIL, ate_o_fim, fabrica, sandbox_falso  # noqa: F401  (fixtures)

SEGUNDA_DEMANDA = "No PagaFacil, quero listar as cobranças vencidas de um cliente, com o total em aberto."


def test_store_filtra_por_projeto_e_traz_o_mais_recente_primeiro():
    from fabrica_agentica.memoria import store

    store.lembrar(store.NS_ADRS, {"projeto": "PagaFacil", "titulo": "ADR antiga"}, chave="a")
    store.lembrar(store.NS_ADRS, {"projeto": "Portal", "titulo": "ADR de outro projeto"}, chave="b")
    store.lembrar(store.NS_ADRS, {"projeto": "PagaFacil", "titulo": "ADR nova"}, chave="c")
    assert [m["titulo"] for m in store.recordar(store.NS_ADRS, "PagaFacil")] == ["ADR nova", "ADR antiga"]
    assert store.recordar(store.NS_ADRS, None) == []  # projeto desconhecido: nada a lembrar


def test_segunda_demanda_do_projeto_recebe_a_memoria_da_primeira(fabrica, sandbox_falso, monkeypatch):
    from fabrica_agentica.memoria import store

    primeira = ate_o_fim(fabrica, "t-mem-1", DEMANDA_PAGAFACIL)["saida"]
    assert primeira["status"] == "entregue"
    historico = store.recordar(store.NS_HISTORICO, "PagaFacil")
    assert historico[0]["demanda_id"] == primeira["demanda_id"] and historico[0]["status"] == "entregue"
    adrs = store.recordar(store.NS_ADRS, "PagaFacil")
    assert adrs[0]["titulo"] == primeira["adr"] and adrs[0]["status"] == "aceita"
    licoes = store.recordar(store.NS_PADROES, "PagaFacil")
    assert primeira["qualidade"]["rodadas"] >= 2 and licoes and licoes[0]["licoes"]  # a 1a rodada reprovou: virou lição
    assert store.recordar(store.ns_privado("arquiteto"), "PagaFacil")  # memória privada de cada especialista

    lembrados = []
    original = store.texto_de_memoria
    monkeypatch.setattr(store, "texto_de_memoria", lambda blocos: lembrados.append(texto := original(blocos)) or texto)
    r = ate_o_fim(fabrica, "t-mem-2", SEGUNDA_DEMANDA)
    assert r["quadro"]["triagem"]["demandas_anteriores"] == [primeira["demanda_id"]]  # a triagem achou a demanda anterior
    textos = [t for t in lembrados if t]
    assert any("ADRS JÁ ACEITAS" in t and primeira["adr"] in t for t in textos)  # o Arquiteto recebeu a ADR anterior
    assert any("LIÇÕES DO PORTÃO DE QUALIDADE" in t for t in textos)  # o Gerador recebeu as lições
    assert len(store.recordar(store.NS_HISTORICO, "PagaFacil")) == 2


def test_falha_no_store_nao_derruba_a_demanda(fabrica, sandbox_falso, monkeypatch):
    from fabrica_agentica.memoria import store

    def quebrado(*_a, **_k):
        raise OSError("disco cheio")

    monkeypatch.setattr(store, "abrir_store", quebrado)
    r = ate_o_fim(fabrica, "t-mem-falha", DEMANDA_PAGAFACIL)
    assert r["saida"]["status"] == "entregue"  # memória é contexto: sem ela, a fábrica segue
