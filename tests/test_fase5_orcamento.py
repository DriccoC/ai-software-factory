"""Fase 5 da etapa 2: guardrail de orçamento por demanda (tokens e tempo), com decisão humana."""

from tests.test_fase2_fabrica import DEMANDA_PAGAFACIL, ate_o_fim, fabrica, sandbox_falso  # noqa: F401  (fixtures)


def test_cada_agente_informa_os_tokens_e_a_saida_soma_o_custo(fabrica, sandbox_falso):
    saida = ate_o_fim(fabrica, "t-custo", DEMANDA_PAGAFACIL)["saida"]
    custo = saida["custo"]
    assert saida["status"] == "entregue" and custo["tokens"] > 0 and custo["tokens_estimados"]  # modo demo: estimados
    assert custo["por_agente"]["gerador"]["chamadas"] == saida["qualidade"]["rodadas"]
    assert custo["por_agente"]["entrega"]["tokens"] == 0  # o agente Entrega é determinístico, não chama modelo
    assert custo["tokens"] == sum(a["tokens"] for a in custo["por_agente"].values())


def test_orcamento_estourado_para_a_demanda_e_encerrar_nao_gera_codigo(fabrica, sandbox_falso, monkeypatch):
    monkeypatch.setenv("ORCAMENTO_TOKENS_DEMANDA", "100")
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-orc")
    pendente = r["pendente"]
    assert pendente["tipo"] == "orcamento" and pendente["opcoes"] == ["ampliar", "encerrar"]
    assert pendente["gasto"]["tokens"] > 100 and "requisitos" in pendente["por_agente"]
    r = fabrica.responder("t-orc", {"decisao": "encerrar", "responsavel": "pytest"})
    assert r["saida"]["status"] == "orcamento_esgotado" and not r["quadro"]["codigo"]
    assert r["quadro"]["aprovacoes"][-1]["tipo"] == "orcamento"


def test_ampliar_o_orcamento_e_decisao_humana_e_a_demanda_segue(fabrica, sandbox_falso, monkeypatch):
    monkeypatch.setenv("ORCAMENTO_TOKENS_DEMANDA", "100")
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-orc-amp")
    assert r["pendente"]["tipo"] == "orcamento"
    gasto = r["pendente"]["gasto"]["tokens"]
    r = fabrica.responder("t-orc-amp", {"decisao": "ampliar", "responsavel": "pytest"})
    assert fabrica.estado("t-orc-amp")["orcamento"]["tokens"] > gasto  # o novo limite cobre o gasto
    assert r["pendente"]["tipo"] in ("orcamento", "aprovacao_plano")  # seguiu até o próximo ponto de decisão humana


# ------------------------------------------------------------------ lista de ferramentas permitidas
def test_cada_especialista_so_tem_ferramentas_da_propria_lista():
    from fabrica_agentica.a2a.transporte import ESPECIALISTAS, modulo_do_agente
    from fabrica_agentica.grafo.guardrails import FERRAMENTAS_PERMITIDAS

    for agente in ESPECIALISTAS:
        no = modulo_do_agente(agente).construir().nodes.get("ferramentas")
        nomes = set(no.runnable.tools_by_name) if no else set()
        assert nomes <= FERRAMENTAS_PERMITIDAS[agente], agente
    escrita = {"escrever_arquivo_workspace", "substituir_trecho_workspace"}
    assert [a for a, f in FERRAMENTAS_PERMITIDAS.items() if f & escrita] == ["gerador"]  # só o Gerador altera código


def test_ferramenta_fora_da_lista_impede_a_construcao_do_agente():
    import pytest

    from fabrica_agentica.agentes.base.especialista import construir_especialista
    from fabrica_agentica.agentes.revisor import agente as revisor
    from fabrica_agentica.ferramentas.repositorio import escrever_arquivo_workspace
    from fabrica_agentica.grafo.guardrails import FerramentaNaoPermitida

    with pytest.raises(FerramentaNaoPermitida, match="escrever_arquivo_workspace"):
        construir_especialista(revisor.CARTAO, revisor.SISTEMA, [escrever_arquivo_workspace], revisor.ParecerRevisao)
