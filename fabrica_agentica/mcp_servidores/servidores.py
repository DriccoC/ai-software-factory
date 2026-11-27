"""Servidores MCP da fábrica (FastMCP, transporte stdio): as integrações ficam fora dos agentes.

    python -m fabrica_agentica.mcp_servidores.servidores backlog | conhecimento | github

- backlog: consulta SQL só de leitura, capacidade da sprint (MAN-06) e feriados.
- conhecimento: busca no Manual de Engenharia e no código do sandbox (RAG; Supabase/PGVector em produção).
- github: busca de issues do repositório do time.

As escritas com efeito colateral (registro no backlog, issues, PR) continuam no agente Entrega, atrás da autorização
humana. Os servidores MCP expõem só leitura: um agente com acesso ao MCP não consegue gravar nada por ele.
"""

from __future__ import annotations

import sys
from typing import Optional

from mcp.server.fastmcp import FastMCP

from fabrica_agentica.ferramentas import catalogo


def servidor_backlog() -> FastMCP:
    mcp = FastMCP("backlog")

    @mcp.tool()
    def consultar_backlog_sql(consulta_sql: str) -> str:
        """Executa uma consulta SQL de LEITURA (SELECT) no banco de backlog do time e devolve as linhas.
        Esquema: projetos, sprints, desenvolvedores, alocacoes, historias, bugs (ver o dicionário de dados)."""
        return catalogo.consultar_backlog_sql.invoke({"consulta_sql": consulta_sql})

    @mcp.tool()
    def calcular_capacidade_sprint(projeto: str, numero_sprint: Optional[int] = None, remover_integrantes: Optional[list[str]] = None) -> str:
        """Calcula a capacidade e o saldo de pontos de uma sprint pela fórmula do MAN-06 (dias úteis sem feriados,
        ausências, fator de foco e reserva de 20%). Omita numero_sprint para a próxima sprint planejada."""
        return catalogo.calcular_capacidade_sprint.invoke({"projeto": projeto, "numero_sprint": numero_sprint,
                                                           "remover_integrantes": remover_integrantes or []})

    @mcp.tool()
    def consultar_feriados(ano: int) -> str:
        """Lista os feriados nacionais brasileiros de um ano."""
        return catalogo.consultar_feriados.invoke({"ano": ano})

    return mcp


def servidor_conhecimento() -> FastMCP:
    mcp = FastMCP("conhecimento")

    @mcp.tool()
    def buscar_manual_engenharia(consulta_otimizada: str, documento: Optional[str] = None) -> str:
        """Busca no Manual de Engenharia (normas MAN-01 a MAN-07). Reescreva a pergunta como consulta técnica densa,
        no vocabulário das normas. `documento` restringe a uma norma (ex.: MAN-04)."""
        return catalogo.buscar_manual_engenharia.invoke({"consulta_otimizada": consulta_otimizada, "documento": documento})

    @mcp.tool()
    def buscar_codigo_sandbox(consulta: str, projeto: Optional[str] = None) -> str:
        """Busca semântica no código da main do repositório sandbox (funções, classes e módulos), com arquivo, símbolo
        e linhas. `projeto` restringe a uma pasta do sandbox (ex.: pagafacil)."""
        return catalogo.buscar_codigo_sandbox.invoke({"consulta": consulta, "projeto": projeto})

    return mcp


def servidor_github() -> FastMCP:
    mcp = FastMCP("github")

    @mcp.tool()
    def buscar_issues_github(termo: str) -> str:
        """Busca issues (abertas ou fechadas) no repositório do time que mencionem o termo, para achar trabalho
        relacionado ou duplicado."""
        return catalogo.buscar_issues_github.invoke({"termo": termo})

    return mcp


SERVIDORES = {"backlog": servidor_backlog, "conhecimento": servidor_conhecimento, "github": servidor_github}


if __name__ == "__main__":
    nome = sys.argv[1] if len(sys.argv) > 1 else ""
    if nome not in SERVIDORES:
        raise SystemExit(f"Use: python -m fabrica_agentica.mcp_servidores.servidores {' | '.join(SERVIDORES)}")
    SERVIDORES[nome]().run()  # stdio
