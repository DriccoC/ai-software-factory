"""Fase 5 da etapa 2: aprovação humana (H1 e H2), Auditor de fidelidade, Entrega e saída estruturada (modo demo)."""

import sqlite3

from langgraph.checkpoint.memory import InMemorySaver

from tests.test_fase2_fabrica import DEMANDA_PAGAFACIL, ate_o_fim, fabrica, sandbox_falso  # noqa: F401  (fixtures)


def _historias(banco) -> int:
    return sqlite3.connect(banco).execute("SELECT COUNT(*) FROM historias").fetchone()[0]


def test_entrega_recusa_agir_sem_autorizacao_humana(sandbox_falso, banco_temporario):
    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import TarefaA2A

    antes = _historias(banco_temporario)
    plano = {"epico": "x", "objetivo": "y", "riscos": [], "historias": [{"titulo": "Como a, quero b, para c", "criterios_aceite": ["Dado"], "pontos": 1, "tarefas": ["t"]}]}
    sem_autorizacao = TarefaA2A(demanda_id="d-x", skill="registrar_backlog", entradas={
        "especificacao": {"projeto": "Portal", "plano": plano}, "aprovacoes": [{"tipo": "plano", "decisao": "aprovar"}]})
    r = TransporteLocal(checkpointer=InMemorySaver()).enviar("entrega", "Entregue.", sem_autorizacao)
    assert r.estado == "failed" and "sem autorização humana" in r.erro
    assert _historias(banco_temporario) == antes


def test_fluxo_pausa_no_h1_antes_de_qualquer_codigo_e_rejeitar_encerra(fabrica, sandbox_falso):
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-h1")
    assert r["pendente"]["tipo"] == "aprovacao_plano" and r["pendente"]["opcoes"] == ["aprovar", "editar", "rejeitar"]
    assert not r["quadro"]["codigo"] and "gerador" not in [x["decisao"] for x in r["rotas"]]
    r = fabrica.responder("t-h1", {"decisao": "rejeitar", "responsavel": "pytest", "observacoes": "fora de prioridade"})
    assert not r["pendente"] and r["saida"]["status"] == "plano_rejeitado" and not r["quadro"]["codigo"]
    assert r["quadro"]["aprovacoes"][-1]["decisao"] == "rejeitar" and r["quadro"]["historico"][-1]["autor"] == "humano"


def test_rejeitar_no_h2_nao_publica_nem_registra(fabrica, sandbox_falso, banco_temporario):
    from fabrica_agentica.ferramentas import repositorio

    antes = _historias(banco_temporario)
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-h2")
    r = fabrica.responder("t-h2", {"decisao": "aprovar", "responsavel": "pytest"})
    assert r["pendente"]["tipo"] == "autorizacao_entrega" and r["pendente"]["modalidade"] == "authorize"
    assert r["pendente"]["auditoria"]["fiel"] is True and r["pendente"]["pr"]["branch"]
    branch = r["pendente"]["pr"]["branch"]
    r = fabrica.responder("t-h2", {"decisao": "rejeitar", "responsavel": "pytest", "motivo": "aguardar a janela de mudança"})
    assert r["saida"]["status"] == "entrega_rejeitada" and not r["quadro"]["entrega"]
    assert not repositorio._git("branch", "--list", branch, git_dir=repositorio.espelho()).strip()  # nada publicado
    assert _historias(banco_temporario) == antes  # nada registrado


def test_entrega_autorizada_publica_no_espelho_e_registra_no_backlog(fabrica, sandbox_falso, banco_temporario):
    from fabrica_agentica.ferramentas import repositorio

    antes = _historias(banco_temporario)
    r = ate_o_fim(fabrica, "t-entrega", DEMANDA_PAGAFACIL)
    saida = r["saida"]
    assert saida["status"] == "entregue" and saida["entrega"]["pr"]["modo"] == "simulado"
    branch = saida["codigo"]["branch"]
    assert repositorio._git("branch", "--list", branch, git_dir=repositorio.espelho()).strip()  # publicada no "remoto" local
    assert _historias(banco_temporario) == antes + len(saida["historias"])
    assert [a["tipo"] for a in saida["aprovacoes"]] == ["plano", "autorizacao_entrega"]
    assert saida["auditoria"]["fiel"] and saida["qualidade"]["decisoes"][-1] == "aprovar" and "gerador" in saida["tempo_por_agente_s"]


def test_auditor_aponta_arquivo_alterado_fora_do_projeto(fabrica, monkeypatch):
    from fabrica_agentica.agentes.gerador import agente as gerador

    original = gerador._implementar_demo

    def com_arquivo_fora(ws, pasta, especificacao, ajustar=False):
        original(ws, pasta, especificacao, ajustar=True)
        (ws / "NOTAS.md").write_text("arquivo fora da pasta do projeto\n", encoding="utf-8")

    monkeypatch.setattr(gerador, "_implementar_demo", com_arquivo_fora)
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-audit")
    r = fabrica.responder("t-audit", {"decisao": "aprovar", "responsavel": "pytest"})
    auditoria = r["pendente"]["auditoria"]
    assert r["pendente"]["tipo"] == "autorizacao_entrega" and auditoria["fiel"] is False
    assert any(i["instrucao"] == "Só arquivos da pasta do projeto são alterados" for i in auditoria["descumpridas"])


def test_provedor_ollama_usa_o_modelo_local(monkeypatch):
    from fabrica_agentica import config

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5:14b")
    config.criar_llm.cache_clear()
    try:
        modelo = config.criar_llm("agente")
        assert type(modelo).__name__ == "ChatOllama" and modelo.model == "qwen2.5:14b" and modelo.temperature == 0
        from fabrica_agentica.agentes.tech_lead.historico import orcamento_padrao

        assert orcamento_padrao() < 24000  # janela de contexto menor no modelo local
    finally:
        config.criar_llm.cache_clear()


# ------------------------------------------------------------------ double-texting
def test_mensagem_nova_com_aprovacao_pendente_e_recusada_e_cancelar_encerra(fabrica):
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-dt")
    assert r["pendente"]["tipo"] == "aprovacao_plano"
    outra = fabrica.enviar("Quero exportar relatórios em PDF no PagaFacil.", "t-dt")
    assert outra["recusado"] and "pendência" in outra["motivo"] and outra["pendente"]["tipo"] == "aprovacao_plano"
    assert fabrica.pendencia("t-dt")["tipo"] == "aprovacao_plano"  # a pendência continua intacta
    cancelada = fabrica.enviar("cancelar", "t-dt")
    assert cancelada["saida"]["status"] == "plano_rejeitado" and fabrica.pendencia("t-dt") is None


def test_mensagens_simultaneas_na_mesma_conversa_sao_enfileiradas(fabrica):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as executor:
        respostas = list(executor.map(lambda texto: fabrica.enviar(texto, "t-fila"),
                                      ["Qual o saldo de pontos da sprint 13 do Portal?", "Qual o saldo de pontos da sprint 13 do Portal?"]))
    assert all("14" in r["resposta"] for r in respostas)
    humanas = [m for m in fabrica.estado("t-fila")["messages"] if m.type == "human"]
    assert len(humanas) == 2  # as duas foram processadas, uma depois da outra


# ------------------------------------------------------------------ decepção: número sem ferramenta
def test_estimador_corrige_numero_que_nao_veio_da_ferramenta():
    from langchain_core.messages import AIMessage, HumanMessage

    from fabrica_agentica.agentes.estimador import agente as estimador

    inventado = {"projeto": "Portal", "sprint_alvo": 13, "total_pontos": 10, "capacidade_liquida": 40, "saldo_disponivel": 14,
                 "cabe_na_sprint": True, "recomendacao": "cabe", "alocacoes": [], "alertas": []}
    # o modelo afirma o saldo sem ter chamado calcular_capacidade_sprint (caso observado com o Qwen 2.5 14B)
    r = estimador.conferir_origem_dos_numeros({"messages": [HumanMessage(content="tarefa"), AIMessage(content="saldo 14")], "resultado": inventado})
    e = r["resultado"]
    assert e["saldo_disponivel"] is None and e["capacidade_liquida"] is None and e["cabe_na_sprint"] is False
    assert e["numeros_conferidos"] is False and "sem cálculo da ferramenta" in e["alertas"][-1]


def test_estimador_mantem_numero_que_veio_da_ferramenta():
    from langchain_core.messages import HumanMessage, ToolMessage

    from fabrica_agentica.agentes.estimador import agente as estimador

    calculo = '{"saldo_disponivel": 14, "capacidade_liquida": 31}'
    estado = {"messages": [HumanMessage(content="tarefa"), ToolMessage(content=calculo, name="calcular_capacidade_sprint", tool_call_id="1")],
              "resultado": {"projeto": "Portal", "total_pontos": 10, "saldo_disponivel": 14, "capacidade_liquida": 31, "cabe_na_sprint": True, "alertas": []}}
    e = estimador.conferir_origem_dos_numeros(estado)["resultado"]
    assert e["numeros_conferidos"] is True and e["saldo_disponivel"] == 14 and e["alertas"] == []


# ------------------------------------------------------------------ achados da execução real com o Qwen
def test_confianca_zero_conta_como_zero_e_porcentagem_e_normalizada():
    from fabrica_agentica.grafo.consenso import calcular_consenso, normalizar_confianca

    assert normalizar_confianca(0.0) == 0.0 and normalizar_confianca(None) == 0.5 and normalizar_confianca(80) == 0.8
    assert normalizar_confianca(100.0) == 1.0 and normalizar_confianca("x") == 0.5
    execucao = {"executou": True, "passaram": 0, "falharam": 1}
    # os pareceres da execução real: Revisor reprova (100), Segurança aprova (100), QA reprova (0)
    c = calcular_consenso({"revisor": {"aprovado": False, "confianca": 100.0}, "seguranca": {"aprovado": True, "confianca": 100.0},
                           "qa": {"aprovado": False, "confianca": 0.0, "execucao": execucao}}, 1)
    assert c["placar"] == -0.1 and c["decisao"] == "indeciso"  # antes: QA 0 virava 0,5 e o placar dava -0,3 (ajustar)


def test_entrega_nao_publica_branch_sem_commit_do_gerador(sandbox_falso):
    from fabrica_agentica.agentes.entrega.agente import publicar_codigo

    estado = {"tarefa": {"demanda_id": "d-sem-commit", "entradas": {"codigo": {"branch": "feat/x", "commit": None}}}}
    pr = publicar_codigo(estado)["resultado"]["pr"]
    assert pr["modo"] == "nao_publicado" and "não produziu commit" in pr["motivo"]


def test_autorizar_auditoria_nao_fiel_sem_justificativa_vale_como_rejeicao(fabrica, sandbox_falso, monkeypatch):
    from fabrica_agentica.agentes.gerador import agente as gerador

    original = gerador._implementar_demo

    def com_arquivo_fora(ws, pasta, especificacao, ajustar=False):
        original(ws, pasta, especificacao, ajustar=True)
        (ws / "NOTAS.md").write_text("fora da pasta do projeto\n", encoding="utf-8")

    monkeypatch.setattr(gerador, "_implementar_demo", com_arquivo_fora)
    fabrica.enviar(DEMANDA_PAGAFACIL, "t-just")
    r = fabrica.responder("t-just", {"decisao": "aprovar", "responsavel": "pytest"})
    assert r["pendente"]["auditoria"]["fiel"] is False and r["pendente"]["exige_justificativa_para_autorizar"] is True
    r = fabrica.responder("t-just", {"decisao": "autorizar", "responsavel": "pytest"})  # sem motivo
    assert r["saida"]["status"] == "entrega_rejeitada" and not r["quadro"]["entrega"]
    assert "sem justificativa" in r["quadro"]["aprovacoes"][-1]["motivo"]
