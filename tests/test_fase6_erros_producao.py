"""Regressões dos erros achados na avaliação da fase 6 (F6.8) que não cabem nos testes do dataset."""

import json
import os
import select
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent

SERVIDOR_BARULHENTO = """
import os, sys
from mcp.server.fastmcp import FastMCP
from fabrica_agentica.mcp_servidores.servidores import rodar_stdio

mcp = FastMCP("teste")

@mcp.tool()
def barulhenta(n: int) -> str:
    print("[auditoria SQL] SELECT", n)
    sys.stdout.write("texto sem quebra de linha")
    os.write(1, b"escrita direta no descritor 1\\n")
    return f"ok {n}"

rodar_stdio(mcp)
"""


class CanalStdio:
    """Cliente JSON-RPC mínimo: cada linha do stdout do servidor TEM de ser uma mensagem JSON válida."""

    def __init__(self, comando: list[str], cwd=RAIZ, env: dict | None = None):
        env = env if env is not None else dict(os.environ, PYTHONPATH=str(RAIZ))
        self.proc = subprocess.Popen(comando, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1)
        self.proximo_id = 0

    def enviar(self, metodo: str, params: dict | None = None, notificacao: bool = False):
        mensagem = {"jsonrpc": "2.0", "method": metodo, **({"params": params} if params is not None else {})}
        if not notificacao:
            mensagem["id"] = self.proximo_id
            self.proximo_id += 1
        self.proc.stdin.write(json.dumps(mensagem) + "\n")
        self.proc.stdin.flush()
        if notificacao:
            return None
        pronto, _, _ = select.select([self.proc.stdout], [], [], 60)
        assert pronto, "sem resposta em 60 s: a resposta se perdeu no stdout"
        linha = self.proc.stdout.readline()
        resposta = json.loads(linha)  # lixo no canal falha aqui
        assert resposta.get("id") == mensagem["id"], linha
        return resposta

    def iniciar(self):
        self.enviar("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "teste", "version": "0"}})
        self.enviar("notifications/initialized", notificacao=True)
        return self

    def chamar(self, ferramenta: str, argumentos: dict) -> str:
        resposta = self.enviar("tools/call", {"name": ferramenta, "arguments": argumentos})
        assert resposta["result"]["isError"] is False, resposta
        return resposta["result"]["content"][0]["text"]

    def fechar(self) -> str:
        try:  # communicate fecha o stdin: o servidor vê EOF e termina
            _, erro = self.proc.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            _, erro = self.proc.communicate()
        return erro


def test_stdout_do_servidor_mcp_so_carrega_o_protocolo():
    """Erro de produção da F6.8: 3 demandas caíram por TimeoutError de 180 s porque o print da auditoria SQL saía no
    mesmo stdout do JSON-RPC e, às vezes, na mesma linha da resposta. Nada que a ferramenta escreva chega ao canal."""
    canal = CanalStdio([sys.executable, "-c", SERVIDOR_BARULHENTO]).iniciar()
    try:
        assert [canal.chamar("barulhenta", {"n": i}) for i in range(15)] == [f"ok {i}" for i in range(15)]
    finally:
        erro = canal.fechar()
    assert "[auditoria SQL] SELECT 3" in erro and "escrita direta no descritor 1" in erro  # o texto foi para o stderr


def test_servidor_backlog_responde_todas_as_consultas_sql():
    canal = CanalStdio([sys.executable, "-m", "fabrica_agentica.mcp_servidores.servidores", "backlog"]).iniciar()
    try:
        for _ in range(10):
            resultado = json.loads(canal.chamar("consultar_backlog_sql", {"consulta_sql": "SELECT nome FROM projetos"}))
            assert resultado["ok"] and {linha["nome"] for linha in resultado["linhas"]} >= {"Portal", "PagaFacil", "AppCampo"}
    finally:
        erro = canal.fechar()
    assert "[auditoria SQL]" in erro


@pytest.mark.parametrize("mensagem,esperado", [
    ("No Portal, quero que o cliente possa pagar a fatura por Pix.", "Portal"),
    ("no pagafácil, quero cancelar uma cobrança pendente", "PagaFacil"),
    ("No Paga Fácil, quero estornar", "PagaFacil"),
    ("No App-Campo, quero anexar fotos", "AppCampo"),
    ("Quero um relatório de vendas por região.", None),
    ("Quero integrar o Portal com o PagaFacil.", None),  # dois projetos: a escolha fica com o LLM ou com a pergunta
    ("Quero um portal de parceiros novo", "Portal"),
])
def test_projeto_citado_pelo_nome(mensagem, esperado):
    from fabrica_agentica.memoria.intencao import projeto_citado

    assert projeto_citado(mensagem) == esperado


def test_projeto_fora_da_lista_e_descartado():
    from fabrica_agentica.memoria.intencao import projeto_canonico

    assert projeto_canonico("paga facil") == "PagaFacil" and projeto_canonico("PORTAL") == "Portal"
    assert projeto_canonico("não especificado") is None and projeto_canonico(None) is None


def test_agente_unico_nao_pergunta_o_projeto_ja_citado(monkeypatch):
    """Erro achado na comparação da F6.6: com o Qwen 14B, o reconhecedor deixava o projeto vazio e o agente único
    perguntava 'Para qual projeto é essa demanda?' em 15 de 21 casos, mesmo com o projeto no texto."""
    from fabrica_agentica.esquemas import IntencaoEntidades
    from fabrica_agentica.memoria import intencao

    class ClassificadorQueEsquece:
        def with_structured_output(self, *a, **k):
            return self

        def invoke(self, _):
            return IntencaoEntidades(intencao="planejar_demanda", projeto=None)

    monkeypatch.setattr(intencao, "criar_llm", lambda papel: ClassificadorQueEsquece())
    reconhecido = intencao.reconhecer("No Portal, quero que o cliente possa pagar a fatura por Pix.")
    estado = intencao.atualizar_estado({}, reconhecido)
    assert estado["projeto"] == "Portal" and intencao.lacunas("planejar_demanda", estado) == []


# ------------------------------------------------------------------ erro 8: conferência dos números do Estimador
def _estado_estimador(texto: str, resultado: dict, argumentos: dict | None, calculo: str | None) -> dict:
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    mensagens = [HumanMessage(content=texto)]
    if argumentos is not None:
        mensagens.append(AIMessage(content="", tool_calls=[{"name": "calcular_capacidade_sprint", "args": argumentos, "id": "c1"}]))
        mensagens.append(ToolMessage(content=calculo, name="calcular_capacidade_sprint", tool_call_id="c1"))
    return {"messages": mensagens, "resultado": resultado}


RESULTADO_SEM_NUMEROS = {"projeto": "Portal", "sprint_alvo": 13, "total_pontos": 12, "capacidade_liquida": None, "saldo_disponivel": None,
                         "cabe_na_sprint": True, "recomendacao": "Cabe: capacidade de 25 e saldo de 14 pontos.", "alocacoes": [], "alertas": []}


def test_estimador_preenche_campos_vazios_com_a_ferramenta():
    """Caso real (nova-sms, media-portal-historico): a ferramenta deu 25/14, o modelo deixou os campos vazios e pôs os
    números só no texto, e a conferência passava sem conferir nada."""
    from fabrica_agentica.agentes.estimador.agente import conferir_origem_dos_numeros

    estado = _estado_estimador("Skill estimar_esforco. Demanda: No Portal, quero lembrete por SMS.", RESULTADO_SEM_NUMEROS,
                               {"projeto": "Portal"}, '{"capacidade_liquida": 25, "saldo_disponivel": 14}')
    e = conferir_origem_dos_numeros(estado)["resultado"]
    assert (e["capacidade_liquida"], e["saldo_disponivel"]) == (25, 14) and e["cabe_na_sprint"] is True
    assert e["numeros_conferidos"] is True and "preenchidos com o cálculo da ferramenta" in e["alertas"][-1]


def test_estimador_sem_ferramenta_nao_conta_como_conferido():
    from fabrica_agentica.agentes.estimador.agente import conferir_origem_dos_numeros

    e = conferir_origem_dos_numeros(_estado_estimador("Demanda: No Portal, quero X.", RESULTADO_SEM_NUMEROS, None, None))["resultado"]
    assert e["numeros_conferidos"] is False and e["saldo_disponivel"] is None


def test_estimador_aponta_ausencia_nao_descontada():
    """Caso real (capacidade-ferias): a demanda dizia que o Bruno estaria de férias, e a capacidade saiu do time completo."""
    from fabrica_agentica.agentes.estimador.agente import conferir_origem_dos_numeros

    texto = "Skill estimar_esforco. Demanda: Para a próxima sprint do Portal, quero filtro por período. O Bruno estará de férias."
    sem = conferir_origem_dos_numeros(_estado_estimador(texto, RESULTADO_SEM_NUMEROS, {"projeto": "Portal"},
                                                        '{"capacidade_liquida": 25, "saldo_disponivel": 14}'))["resultado"]
    assert sem["numeros_conferidos"] is False and "time completo" in sem["alertas"][-1]
    com = conferir_origem_dos_numeros(_estado_estimador(texto, RESULTADO_SEM_NUMEROS, {"projeto": "Portal", "remover_integrantes": ["Bruno"]},
                                                        '{"capacidade_liquida": 20, "saldo_disponivel": 9}'))["resultado"]
    assert com["numeros_conferidos"] is True and (com["capacidade_liquida"], com["saldo_disponivel"]) == (20, 9)
    assert not any("time completo" in a for a in com["alertas"])



# ------------------------------------------------------------------ erros 2 e 3: MCP e tags no Agent Server
def test_servidor_mcp_abre_de_qualquer_pasta(tmp_path, monkeypatch):
    """Erro 2: o Agent Server roda de servidores/<x>, e o subprocesso do MCP não achava o pacote."""
    from fabrica_agentica.mcp_servidores.cliente import conexao_stdio

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    conexao = conexao_stdio("backlog")
    assert conexao["cwd"] == str(RAIZ) and conexao["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(RAIZ)
    canal = CanalStdio([conexao["command"], *conexao["args"]], cwd=conexao["cwd"], env=conexao["env"]).iniciar()
    try:
        assert "PagaFacil" in canal.chamar("consultar_backlog_sql", {"consulta_sql": "SELECT nome FROM projetos"})
    finally:
        canal.fechar()


@pytest.mark.parametrize("modulo,agente", [("fabrica_agentica.agentes.estimador.agente", "estimador"),
                                           ("fabrica_agentica.agentes.tech_lead.supervisor", "tech_lead")])
def test_grafo_publicado_leva_a_tag_do_agente(modulo, agente):
    """Erro 3: as tags gravadas na configuração do assistant não chegavam aos traces; agora vêm do grafo publicado."""
    import importlib

    grafo = importlib.import_module(modulo).grafo
    assert f"agente:{agente}" in grafo.config["tags"] and grafo.config["metadata"]["agente"] == agente
