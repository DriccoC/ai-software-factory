"""Fase 7: roteamento reconstruído (Agent Router da entrada e controlador do Blackboard)."""

import pytest

from tests.test_fase2_fabrica import DEMANDA_PAGAFACIL, fabrica, sandbox_falso  # noqa: F401  (fixtures)


def _cartoes():
    from fabrica_agentica.agentes.tech_lead import supervisor

    return [supervisor.CARTAO, *supervisor._cartoes().values()]


# ------------------------------------------------------------------ F7.2: Agent Router da entrada
def test_grafo_de_capacidades_vem_dos_agent_cards():
    from fabrica_agentica.agentes.tech_lead.agent_router import grafo_de_capacidades

    grafo = grafo_de_capacidades(_cartoes())
    assert grafo[("implementar", "funcionalidade")] == [("tech_lead", "atender_demanda")]
    assert grafo[("verificar", "dependencia")] == [("tech_lead", "atender_consulta")]
    assert ("corrigir", "norma") not in grafo  # ninguém reivindica: a mensagem é recusada


@pytest.mark.parametrize("acao,recurso,skill,legada", [
    ("implementar", "funcionalidade", "atender_demanda", "planejar_demanda"),
    ("corrigir", "funcionalidade", "atender_demanda", "planejar_demanda"),
    ("verificar", "dependencia", "atender_consulta", "checar_dependencia"),
    ("consultar", "norma", "atender_consulta", "consultar_padrao"),
    ("consultar", "sprint", "atender_consulta", "consultar_backlog"),
    ("corrigir", "norma", None, None),
])
def test_rota_sai_do_grafo_e_nao_do_assunto(monkeypatch, acao, recurso, skill, legada):
    """O caso da fase 6: uma demanda que cita biblioteca e versão é implementar, e o grafo a manda para a demanda."""
    from fabrica_agentica.agentes.tech_lead import agent_router

    def extrair(mensagem, entidades=None):
        return agent_router.IntencaoRoteavel(acao=acao, recurso=recurso, pacote="pyjwt", versao="2.8.0", projeto="Portal")

    monkeypatch.setattr(agent_router, "extrair_intencao", extrair)
    rota = agent_router.rotear("No Portal, quero validar os tokens JWT usando a pyjwt 2.8.0.", _cartoes())
    assert rota.skill == skill and rota.suportada == (skill is not None)
    if skill:
        assert rota.intencao_legada == legada and rota.entidades["pacote"] == "pyjwt"


def test_mensagem_sem_capacidade_e_recusada_sem_executar(monkeypatch):
    from fabrica_agentica.agentes.tech_lead import agent_router, supervisor

    monkeypatch.setattr(agent_router, "extrair_intencao",
                        lambda mensagem, entidades=None: agent_router.IntencaoRoteavel(acao="corrigir", recurso="norma"))
    grafo = supervisor.construir_supervisor().compile()
    r = grafo.invoke({"messages": [("user", "Corrija a norma de deploy do manual.")]}, {"configurable": {"thread_id": "t-fora"}})
    assert r["entrada"]["skill"] is None and "Não sei atender esse pedido" in r["messages"][-1].content
    assert not r.get("demanda_id")  # nenhuma demanda aberta, nenhum agente acionado


def test_entrada_registra_a_decisao_do_agent_router(fabrica):  # noqa: F811
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-entrada")
    assert r["entrada"]["skill"] == "atender_demanda" and (r["entrada"]["acao"], r["entrada"]["recurso"]) == ("implementar", "funcionalidade")
    assert r["quadro"]["demanda"]["intencao"] == {"acao": "implementar", "recurso": "funcionalidade"} and r.get("rotas")


# ------------------------------------------------------------------ F7.2: controlador do Blackboard
def test_controlador_faz_esperar_quem_le_o_que_outra_elegivel_escreve():
    from fabrica_agentica.grafo.controle import FonteConhecimento, selecionar

    fontes = [FonteConhecimento("b", frozenset({"x"}), frozenset({"y"}), 1), FonteConhecimento("a", frozenset(), frozenset({"x"}), 2)]
    selecao = selecionar(fontes, lambda nome, s: True, {})
    assert selecao.escolhido == "a" and selecao.aguardando == {"b": ["x"]}  # a dependência vence a prioridade


def test_controlador_converge_e_desempata_ciclo():
    from fabrica_agentica.grafo.controle import FonteConhecimento, selecionar

    assert selecionar([], lambda n, s: True, {}).escolhido == "concluir"
    ciclo = [FonteConhecimento("a", frozenset({"y"}), frozenset({"x"}), 1), FonteConhecimento("b", frozenset({"x"}), frozenset({"y"}), 2)]
    assert selecionar(ciclo, lambda n, s: True, {}).escolhido == "a"  # ciclo de dependência: vale a prioridade


def test_roteamento_do_meio_nao_chama_llm(fabrica, monkeypatch):  # noqa: F811
    """O controlador não usa LLM: a demanda vai de ponta a ponta sem o esquema de decisão do roteador antigo."""
    from fabrica_agentica.demo import roteiro

    assert "DecisaoRoteamento" not in roteiro.ESTRUTURADORES
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-sem-llm")
    assert [x["decisao"] for x in r["rotas"]][:4] == ["requisitos", "arquiteto", "estimador", "aprovacao_plano"]


def test_verificar_qualquer_recurso_de_informacao_e_consulta():
    """Regressão da sonda (F7.2): 'Existe alguma issue sobre login social?' saiu como verificar:sprint e era recusada."""
    from fabrica_agentica.agentes.tech_lead.agent_router import grafo_de_capacidades

    grafo = grafo_de_capacidades(_cartoes())
    assert all(grafo[("verificar", r)] == [("tech_lead", "atender_consulta")] for r in ("backlog", "sprint", "funcionalidade", "norma", "dependencia"))


# ------------------------------------------------------------------ F7.3: watchdog
class TransporteRoteirizado:
    """Transporte falso: devolve, chamada a chamada, o que o roteiro mandar (erro, demora ou sucesso)."""

    nome = "falso"

    def __init__(self, roteiro):
        self.roteiro, self.chamadas = list(roteiro), []

    def enviar(self, agente, instrucao, tarefa, callbacks=None, ao_evento=None):
        import time

        from fabrica_agentica.agentes.base.contrato import RespostaAgente

        self.chamadas.append({"agente": agente, "instrucao": instrucao, "tentativa": tarefa.tentativa, "contingencia": tarefa.contingencia})
        passo = self.roteiro.pop(0) if self.roteiro else "ok"
        if isinstance(passo, float):  # demora
            time.sleep(passo)
            passo = "ok"
        if passo == "ok":
            return RespostaAgente(agente=agente, estado="completed", context_id=f"c{tarefa.tentativa}", artefato={"ok": True}, duracao_s=1.0)
        return RespostaAgente(agente=agente, estado="failed", context_id=f"c{tarefa.tentativa}", erro=passo)


def _watchdog(roteiro, **kw):
    from fabrica_agentica.a2a.watchdog import Watchdog

    transporte = TransporteRoteirizado(roteiro)
    pausas = []
    kw.setdefault("prazos_iniciais", {})
    return Watchdog(transporte, novas_tentativas=3, backoff_s=2, dormir=pausas.append, **kw), transporte, pausas


def _tarefa():
    from fabrica_agentica.agentes.base.contrato import TarefaA2A

    return TarefaA2A(demanda_id="d1", skill="propor_solucao")


REPETICAO = "ResponseError: prediction aborted, token repeat limit reached (status code: -1)"


def test_watchdog_tenta_de_novo_com_mutacao_do_prompt():
    """O achado 9 da fase 6: a repetição abortada pelo Ollama derrubava a demanda; agora a 2ª tentativa pede concisão."""
    watchdog, transporte, pausas = _watchdog([REPETICAO, "ok"])
    resposta = watchdog.enviar("arquiteto", "Skill propor_solucao. Demanda: X", _tarefa())
    assert resposta.estado == "completed" and [t["estado"] for t in resposta.tentativas] == ["failed", "completed"]
    assert resposta.tentativas[0]["classe"] == "repeticao" and resposta.tentativas[1]["mutacao"] == "repeticao"
    segunda = transporte.chamadas[1]
    assert segunda["instrucao"].startswith("ATENÇÃO, NOVA TENTATIVA: a tentativa anterior entrou em repetição")
    assert segunda["tentativa"] == 2 and not segunda["contingencia"] and pausas == [2]


def test_watchdog_usa_contingencia_na_ultima_tentativa_com_backoff_exponencial():
    watchdog, transporte, pausas = _watchdog(["JSON inválido", REPETICAO, "ConnectError: recusada", "ok"])
    resposta = watchdog.enviar("arquiteto", "instr", _tarefa())
    assert resposta.estado == "completed" and len(resposta.tentativas) == 4
    assert [c["contingencia"] for c in transporte.chamadas] == [False, False, False, True]
    assert [c["tentativa"] for c in transporte.chamadas] == [1, 2, 3, 4]  # threads novas a cada tentativa
    assert pausas == [2, 4, 8]  # backoff exponencial
    assert transporte.chamadas[3]["instrucao"] == "instr"  # falha transitória: repete sem mutação


def test_watchdog_corta_pelo_prazo():
    watchdog, _, _ = _watchdog([1.5, 1.5, 1.5, 1.5], prazo_minimo_s=0.2, prazos_iniciais={"arquiteto": 0.2})
    resposta = watchdog.enviar("arquiteto", "instr", _tarefa())
    assert resposta.estado == "failed" and all(t["classe"] == "tempo" for t in resposta.tentativas)
    assert "prazo do watchdog" in resposta.erro and "4 tentativa(s)" in resposta.erro


def test_watchdog_nao_repete_falha_permanente():
    watchdog, transporte, _ = _watchdog(["LookupError: Nenhum assistant para o grafo 'arquiteto'"])
    resposta = watchdog.enviar("arquiteto", "instr", _tarefa())
    assert resposta.estado == "failed" and len(transporte.chamadas) == 1 and resposta.tentativas[0]["classe"] == "permanente"


def test_prazo_segue_o_p95_movel():
    watchdog, _, _ = _watchdog([], prazo_minimo_s=0.0, prazos_iniciais={"estimador": 426.0})
    assert watchdog.prazo("estimador") == 426.0  # calibração da F6.7 enquanto não há medidas
    for duracao in (100, 110, 120, 130, 140, 200):
        watchdog._registrar_duracao("estimador", duracao)
    assert watchdog.prazo("estimador") == pytest.approx(1.5 * 185.0)  # p95 interpolado das 6 medidas


def test_circuit_breaker_abre_e_fecha():
    relogio = {"t": 0.0}
    watchdog, transporte, _ = _watchdog(["x", "x", "x", "x"] * 3, relogio=lambda: relogio["t"], limiar_circuito=3, pausa_circuito_s=300)
    watchdog.novas_tentativas = 0
    for _ in range(3):
        assert watchdog.enviar("qa", "i", _tarefa()).estado == "failed"
    chamadas = len(transporte.chamadas)
    aberto = watchdog.enviar("qa", "i", _tarefa())
    assert "CircuitoAberto" in aberto.erro and len(transporte.chamadas) == chamadas  # falha na hora, sem chamar o agente
    relogio["t"] = 301.0
    transporte.roteiro = ["ok"]
    assert watchdog.enviar("qa", "i", _tarefa()).estado == "completed" and watchdog.circuito("qa")["estado"] == "fechado"


def test_falha_depois_do_watchdog_escala_para_a_pessoa(sandbox_falso, banco_temporario, monkeypatch):  # noqa: F811
    """Escalada adiada: só depois das novas tentativas a falha sobe, com o pacote de contexto; a pessoa decide."""
    from langgraph.checkpoint.memory import InMemorySaver

    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import RespostaAgente
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    class ArquitetoQueFalha(TransporteLocal):
        def __init__(self):
            super().__init__(checkpointer=InMemorySaver())
            self.tentativas_arquiteto = []

        def enviar(self, agente, instrucao, tarefa, callbacks=None, ao_evento=None):
            if agente == "arquiteto" and tarefa.tentativa < 11:  # falha nas 4 tentativas da 1ª rodada
                self.tentativas_arquiteto.append(tarefa.tentativa)
                return RespostaAgente(agente=agente, estado="failed", context_id="c", erro=REPETICAO)
            return super().enviar(agente, instrucao, tarefa, callbacks, ao_evento)

    transporte = ArquitetoQueFalha()
    fab = Fabrica(transporte=transporte, checkpointer=InMemorySaver())
    r = fab.enviar(DEMANDA_PAGAFACIL, "t-falha")
    assert r["pendente"]["tipo"] == "falha_de_agente" and r["pendente"]["agente"] == "arquiteto"
    assert transporte.tentativas_arquiteto == [1, 2, 3, 4] and len(r["pendente"]["tentativas"]) == 4
    r = fab.responder("t-falha", {"escolha": "tentar_de_novo"})
    assert r["pendente"]["tipo"] == "aprovacao_plano" and r["quadro"]["arquitetura"]  # 2ª rodada (tentativa 11) deu certo
