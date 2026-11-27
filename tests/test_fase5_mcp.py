"""Fase 5 da etapa 2: integrações por servidores MCP (FastMCP + langchain-mcp-adapters)."""

import asyncio
import json

import pytest

from tests.test_fase2_fabrica import DEMANDA_PAGAFACIL, ate_o_fim, fabrica, sandbox_falso  # noqa: F401  (fixtures)

LEITURA = {"backlog": {"consultar_backlog_sql", "calcular_capacidade_sprint", "consultar_feriados"},
           "conhecimento": {"buscar_manual_engenharia", "buscar_codigo_sandbox"}, "github": {"buscar_issues_github"}}


def test_servidores_mcp_expoem_so_ferramentas_de_leitura():
    from fabrica_agentica.mcp_servidores.servidores import SERVIDORES

    for nome, fabrica_servidor in SERVIDORES.items():
        ferramentas = asyncio.run(fabrica_servidor().list_tools())
        assert {f.name for f in ferramentas} == LEITURA[nome]
        assert all(f.description for f in ferramentas)


def test_sem_a_flag_os_agentes_usam_o_catalogo_local(monkeypatch):
    from fabrica_agentica.ferramentas import catalogo
    from fabrica_agentica.mcp_servidores.cliente import ferramentas_de

    monkeypatch.delenv("FABRICA_FERRAMENTAS", raising=False)
    assert ferramentas_de(["calcular_capacidade_sprint"]) == [catalogo.calcular_capacidade_sprint]


@pytest.fixture()
def com_mcp(monkeypatch):
    monkeypatch.setenv("FABRICA_FERRAMENTAS", "mcp")


def test_ponte_mcp_devolve_o_mesmo_resultado_e_mantem_o_guardrail(com_mcp):
    from fabrica_agentica.ferramentas import catalogo
    from fabrica_agentica.mcp_servidores.cliente import ferramentas_de

    capacidade, sql = ferramentas_de(["calcular_capacidade_sprint", "consultar_backlog_sql"])
    assert "servidor MCP 'backlog'" in capacidade.description
    via_mcp = json.loads(capacidade.invoke({"projeto": "Portal", "numero_sprint": 13}))
    direto = json.loads(catalogo.calcular_capacidade_sprint.invoke({"projeto": "Portal", "numero_sprint": 13}))
    assert via_mcp == direto and via_mcp["saldo_disponivel"] == 14
    recusa = json.loads(sql.invoke({"consulta_sql": "DELETE FROM historias"}))
    assert recusa["ok"] is False and "Somente consultas de leitura" in recusa["erro"]


def test_fluxo_completo_com_as_ferramentas_vindo_do_mcp(com_mcp, fabrica, sandbox_falso):
    from fabrica_agentica.mcp_servidores.cliente import PonteMCP

    antes = PonteMCP.instancia().chamadas.copy()
    r = ate_o_fim(fabrica, "t-mcp", DEMANDA_PAGAFACIL)
    assert r["saida"]["status"] == "entregue" and r["quadro"]["estimativa"]
    novas = PonteMCP.instancia().chamadas - antes
    assert novas["calcular_capacidade_sprint"] >= 1  # o Estimador calculou a capacidade pelo servidor MCP 'backlog'
    assert novas["buscar_issues_github"] >= 1  # a triagem do supervisor buscou chamados pelo servidor MCP 'github'
