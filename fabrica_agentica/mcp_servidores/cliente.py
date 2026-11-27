"""Ponte entre os agentes (grafos síncronos) e os servidores MCP (sessões assíncronas).

`ferramentas_de(nomes)` devolve as ferramentas pelo nome. Com FABRICA_FERRAMENTAS=mcp, elas vêm dos servidores MCP
(langchain-mcp-adapters), com sessões stdio abertas uma vez por processo e mantidas num event loop próprio; cada
chamada síncrona do ToolNode é encaminhada a esse loop. Sem a variável (padrão dos testes e do modo demo), vêm do
catálogo local, com os mesmos nomes e esquemas.
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from collections import Counter
from contextlib import AsyncExitStack
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool

from fabrica_agentica.config import RAIZ
from fabrica_agentica.ferramentas import catalogo

SERVIDOR_DA_FERRAMENTA = {
    "consultar_backlog_sql": "backlog",
    "calcular_capacidade_sprint": "backlog",
    "consultar_feriados": "backlog",
    "buscar_manual_engenharia": "conhecimento",
    "buscar_codigo_sandbox": "conhecimento",
    "buscar_issues_github": "github",
}


def usar_mcp() -> bool:
    return os.getenv("FABRICA_FERRAMENTAS", "direto").strip().lower() == "mcp"


def conexao_stdio(servidor: str) -> dict:
    """Como abrir o subprocesso de um servidor MCP.

    O subprocesso precisa achar o pacote qualquer que seja a pasta de quem o abre: o Agent Server roda de
    servidores/especialistas, e dali `python -m fabrica_agentica...` falhava com ModuleNotFoundError (erro de produção
    da F6.8). Pasta e PYTHONPATH fixados na raiz do projeto."""
    raiz = str(RAIZ)
    ambiente = dict(os.environ)
    ambiente["PYTHONPATH"] = os.pathsep.join([raiz, *[c for c in ambiente.get("PYTHONPATH", "").split(os.pathsep) if c and c != raiz]])
    return {"transport": "stdio", "command": sys.executable, "cwd": raiz,
            "args": ["-m", "fabrica_agentica.mcp_servidores.servidores", servidor], "env": ambiente}


class PonteMCP:
    _instancia: "PonteMCP | None" = None
    _trava = threading.Lock()

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, name="ponte-mcp", daemon=True).start()
        self._pilha = AsyncExitStack()
        self._ferramentas: dict[str, dict[str, BaseTool]] = {}
        self.chamadas: Counter[str] = Counter()  # chamadas por ferramenta, para observabilidade e testes

    @classmethod
    def instancia(cls) -> "PonteMCP":
        with cls._trava:
            if cls._instancia is None:
                cls._instancia = PonteMCP()
            return cls._instancia

    async def _abrir(self, servidor: str) -> dict[str, BaseTool]:
        from langchain_mcp_adapters.client import MultiServerMCPClient
        from langchain_mcp_adapters.tools import load_mcp_tools

        cliente = MultiServerMCPClient({servidor: conexao_stdio(servidor)})
        sessao = await self._pilha.enter_async_context(cliente.session(servidor))  # sessão fica aberta até o fim do processo
        return {f.name: f for f in await load_mcp_tools(sessao)}

    def ferramentas(self, servidor: str) -> dict[str, BaseTool]:
        if servidor not in self._ferramentas:
            remotas = asyncio.run_coroutine_threadsafe(self._abrir(servidor), self.loop).result(timeout=120)
            self._ferramentas[servidor] = {nome: self._sincrona(f, servidor) for nome, f in remotas.items()}
        return self._ferramentas[servidor]

    def _sincrona(self, remota: BaseTool, servidor: str) -> BaseTool:
        def chamar(**argumentos: Any) -> Any:
            argumentos = {k: v for k, v in argumentos.items() if v is not None}
            self.chamadas[remota.name] += 1
            resultado = asyncio.run_coroutine_threadsafe(remota.ainvoke(argumentos), self.loop).result(timeout=180)
            if isinstance(resultado, list):  # blocos de conteúdo MCP -> texto
                return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in resultado)
            return resultado

        return StructuredTool.from_function(func=chamar, name=remota.name, args_schema=remota.args_schema,
                                            description=f"{remota.description} [ferramenta do servidor MCP '{servidor}']")


def ferramentas_de(nomes: list[str]) -> list[BaseTool]:
    """As ferramentas pelo nome: dos servidores MCP (FABRICA_FERRAMENTAS=mcp) ou do catálogo local."""
    if not usar_mcp():
        return [getattr(catalogo, nome) for nome in nomes]
    ponte = PonteMCP.instancia()
    return [ponte.ferramentas(SERVIDOR_DA_FERRAMENTA[nome])[nome] for nome in nomes]
