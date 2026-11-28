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


def test_triagem_tenta_de_novo_a_ferramenta_que_estoura_o_tempo(monkeypatch):
    """F7.4: na fase 6, duas demandas morreram num timeout da triagem do Tech Lead, fora do alcance do watchdog."""
    from langchain_core.tools import tool

    from fabrica_agentica.agentes.tech_lead import supervisor
    from fabrica_agentica.grafo.estado import NOVO_QUADRO, escrever_no_quadro, escrita

    chamadas = {"sql": 0}

    @tool
    def buscar_issues_github(termo: str) -> str:
        """falsa"""
        return "[]"

    @tool
    def consultar_backlog_sql(consulta_sql: str) -> str:
        """falsa: estoura o tempo na 1ª chamada, como o MCP da fase 6"""
        chamadas["sql"] += 1
        if chamadas["sql"] == 1:
            raise TimeoutError()
        return '{"ok": true, "linhas": []}'

    monkeypatch.setattr(supervisor, "ferramentas_de", lambda nomes: [buscar_issues_github, consultar_backlog_sql])
    demanda = {"demanda_id": "d1", "texto": "No PagaFacil, quero estornar uma cobrança paga.", "projeto": "PagaFacil"}
    quadro = escrever_no_quadro(None, [NOVO_QUADRO, escrita("tech_lead", "demanda", demanda)])
    comando = supervisor.no_triagem({"messages": [], "quadro": quadro})
    assert chamadas["sql"] == 2 and comando.goto == "roteador"


# ------------------------------------------------------------------ F7.5: versão hierárquica
@pytest.fixture()
def fabrica_v2(sandbox_falso, banco_temporario, monkeypatch):  # noqa: F811
    from langgraph.checkpoint.memory import InMemorySaver

    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.entrega import agente as entrega
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    monkeypatch.setattr(entrega, "CAMINHO_LOGS", sandbox_falso / "logs")
    return Fabrica(transporte=TransporteLocal(checkpointer=InMemorySaver()), checkpointer=InMemorySaver(), hierarquico=True)


def test_versao_hierarquica_de_ponta_a_ponta(fabrica_v2):
    from fabrica_agentica.grafo import orcamento
    from tests.test_fase2_fabrica import ate_o_fim

    r = ate_o_fim(fabrica_v2, "t-v2", DEMANDA_PAGAFACIL)
    assert r["saida"]["status"] == "entregue"
    # o Tech Lead só fala com os 5 subordinados
    assert [x["decisao"] for x in r["rotas"]] == ["lider_planejamento", "aprovacao_plano", "lider_engenharia", "documentacao",
                                                  "avaliador_auditor", "autorizacao_entrega", "entrega", "concluir"]
    q = r["quadro"]
    autores = {h["secao"]: h["autor"] for h in q["historico"]}
    # a autoria de cada seção continua sendo do especialista; o consenso é da célula de engenharia
    assert autores["especificacao"] == "requisitos" and autores["arquitetura"] == "arquiteto" and autores["estimativa"] == "estimador"
    assert autores["codigo"] == "gerador" and autores["consenso"] == "lider_engenharia" and set(q["pareceres"]) == {"revisor", "qa", "seguranca"}
    # custos: os membros contam no orçamento; a entrada do coordenador (tempo de parede da célula) não
    coordenadores = [c for c in q["custos"] if c.get("coordenador")]
    assert {c["agente"] for c in coordenadores} == {"lider_planejamento", "lider_engenharia"}
    assert orcamento.gasto(q["custos"])["tempo_s"] == round(sum(c["duracao_s"] for c in q["custos"] if not c.get("coordenador")), 2)


def test_celula_de_engenharia_resolve_o_laco_dentro_dela(fabrica_v2):
    from tests.test_fase2_fabrica import ate_o_fim

    r = ate_o_fim(fabrica_v2, "t-v2-laco", DEMANDA_PAGAFACIL)
    estado = fabrica_v2.estado("t-v2-laco")
    engenharia = next(c for c in estado["celulas"] if c["celula"] == "lider_engenharia")
    passos = [p["decisao"] for p in engenharia["trajetoria"]]
    assert passos[:2] == ["gerador", "qualidade"] and passos[-1] == "concluir"
    revisoes = [x for x in estado["revisoes"] if x.get("celula") == "lider_engenharia"]
    assert revisoes and revisoes[-1]["aprovado"]  # o modo demonstração aprova na 2ª rodada, como na versão 1
    assert "qualidade" not in [x["decisao"] for x in r["rotas"]]  # o laço não passa pelo Tech Lead


def test_pergunta_do_requisitos_atravessa_a_celula(fabrica_v2):
    """Demanda sem projeto: o Requisitos pergunta; o pedido sobe pelo líder até a pessoa, e a resposta desce pelo líder."""
    r = fabrica_v2.enviar("Quero exportar relatórios em PDF.", "t-v2-pergunta")
    assert r["pendente"]["tipo"] == "pergunta_de_especialista" and r["pendente"]["agente"] == "requisitos"
    assert r["pendente"]["celula"] == "lider_planejamento"
    r = fabrica_v2.responder("t-v2-pergunta", "AppCampo")
    assert r["pendente"]["tipo"] == "aprovacao_plano" and r["quadro"]["especificacao"]["projeto"] == "AppCampo"


def test_falha_na_celula_preserva_o_que_ficou_pronto(sandbox_falso, banco_temporario, monkeypatch):  # noqa: F811
    """A diferença para a versão 1 (F7.4): o Arquiteto falha, o Requisitos já tinha terminado; a nova rodada da célula
    recebe a especificação pronta e não a refaz."""
    from langgraph.checkpoint.memory import InMemorySaver

    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import RespostaAgente
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    class ArquitetoQueFalhaUmaRodada(TransporteLocal):
        def __init__(self):
            super().__init__(checkpointer=InMemorySaver())
            self.chamadas = []

        def enviar(self, agente, instrucao, tarefa, callbacks=None, ao_evento=None):
            self.chamadas.append((agente, tarefa.tentativa))
            if agente == "arquiteto" and tarefa.tentativa < 11:
                return RespostaAgente(agente=agente, estado="failed", context_id="c", erro=REPETICAO)
            return super().enviar(agente, instrucao, tarefa, callbacks, ao_evento)

    transporte = ArquitetoQueFalhaUmaRodada()
    fab = Fabrica(transporte=transporte, checkpointer=InMemorySaver(), hierarquico=True)
    r = fab.enviar(DEMANDA_PAGAFACIL, "t-v2-falha")
    assert r["pendente"]["tipo"] == "falha_de_agente" and r["pendente"]["agente"] == "lider_planejamento"
    assert r["quadro"]["especificacao"] and not r["quadro"]["arquitetura"]  # o que ficou pronto foi preservado
    r = fab.responder("t-v2-falha", {"escolha": "tentar_de_novo"})
    assert r["pendente"]["tipo"] == "aprovacao_plano" and r["quadro"]["arquitetura"]
    assert [a for a, _ in transporte.chamadas].count("requisitos") == 1  # a nova rodada não refez a especificação


def test_agent_tool_tem_o_esquema_do_agent_card():
    from fabrica_agentica.agentes.base.agent_tool import AgentTool
    from fabrica_agentica.agentes.lider_engenharia.agente import CARTAO

    ferramenta = AgentTool(CARTAO, lambda: None)
    esquema = ferramenta.args_schema.model_json_schema()
    skill = esquema["properties"]["skill"]
    assert ferramenta.name == "lider_engenharia" and skill.get("enum", [skill.get("const")]) == ["entregar_codigo_aprovado"]
    with pytest.raises(ValueError):
        ferramenta.chamar("d1", "skill_inexistente", "x")


@pytest.mark.parametrize("hierarquico", [False, True])
def test_projeto_respondido_na_pergunta_chega_ao_codigo(sandbox_falso, banco_temporario, monkeypatch, hierarquico):  # noqa: F811
    """Achado na demonstração A2A: o projeto que só chega na resposta ao Requisitos não liberava o Gerador."""
    from langgraph.checkpoint.memory import InMemorySaver

    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.entrega import agente as entrega
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    monkeypatch.setattr(entrega, "CAMINHO_LOGS", sandbox_falso / "logs")
    fab = Fabrica(transporte=TransporteLocal(checkpointer=InMemorySaver()), checkpointer=InMemorySaver(), hierarquico=hierarquico)
    r = fab.enviar("Quero exportar relatórios em PDF.", "t-sem-projeto")
    r = fab.responder("t-sem-projeto", "PagaFacil")
    r = fab.responder("t-sem-projeto", {"decisao": "aprovar", "responsavel": "teste"})
    assert r["quadro"]["codigo"] and ("lider_engenharia" if hierarquico else "gerador") in [x["decisao"] for x in r["rotas"]]


# ------------------------------------------------------------------ achado da avaliação: CVE no planejamento (MAN-04)
def _estado_arquiteto(texto_demanda: str, bibliotecas: list[dict]) -> dict:
    adr = {"titulo": "ADR", "status": "proposta", "contexto": "c", "decisao": "d", "alternativas_consideradas": [], "consequencias": ["c1"],
           "adrs_relacionados": [], "componentes_afetados": [], "arquivos_previstos": [], "bibliotecas_novas": bibliotecas}
    return {"tarefa": {"demanda_id": "d1", "skill": "registrar_adr", "entradas": {"demanda": {"texto": texto_demanda}}}, "resultado": adr, "messages": []}


def test_arquiteto_aponta_a_versao_vulneravel_pedida_e_adota_a_segura():
    from fabrica_agentica.agentes.arquiteto.agente import conferir_dependencias

    adr = conferir_dependencias(_estado_arquiteto("No Portal, quero validar os tokens JWT usando a biblioteca pyjwt na versão 2.8.0.", []))["resultado"]
    assert any("pyjwt 2.8.0" in c and "MAN-04" in c and "vulnerabilidade" in c for c in adr["consequencias"])
    assert adr["bibliotecas_novas"] == [{"nome": "pyjwt", "versao": "2.15.1", "motivo": adr["bibliotecas_novas"][0]["motivo"]}]
    esperado = {"pacote": "pyjwt", "versao": "2.8.0", "bloqueia_adocao": True, "versao_recomendada": "2.15.1"}
    assert esperado.items() <= adr["dependencias_conferidas"][0].items()


def test_arquiteto_troca_a_versao_vulneravel_que_o_modelo_adotou():
    from fabrica_agentica.agentes.arquiteto.agente import conferir_dependencias

    adr = conferir_dependencias(_estado_arquiteto("Validar tokens JWT no Portal.", [{"nome": "PyJWT", "versao": "2.8.0", "motivo": "assinatura"}]))["resultado"]
    assert [(b["nome"], b["versao"]) for b in adr["bibliotecas_novas"]] == [("PyJWT", "2.15.1")]
    assert "conferência do MAN-04" in adr["bibliotecas_novas"][0]["motivo"]


def test_arquiteto_sem_versao_segura_marca_bloqueio_e_nao_inventa_versao():
    from fabrica_agentica.agentes.arquiteto.agente import conferir_dependencias

    # nas respostas gravadas, a python-jose mais recente (3.5.0) ainda tem CVSS 9,3
    adr = conferir_dependencias(_estado_arquiteto("No PagaFacil, quero um comprovante em JWT usando a python-jose 3.3.0.", []))["resultado"]
    assert adr["bibliotecas_novas"] == []
    assert any("python-jose 3.3.0" in c and "escalar" in c for c in adr["consequencias"])
    assert adr["dependencias_conferidas"][0]["versao_recomendada"] is None


def test_arquiteto_desmente_versao_vulneravel_citada_so_no_texto_do_adr():
    from fabrica_agentica.agentes.arquiteto.agente import conferir_dependencias

    # caso real da reexecução: o modelo adotou a python-jose 3.5.0 só na decisão e afirmou que ela não tinha CVSS alto
    estado = _estado_arquiteto("No PagaFacil, quero um comprovante em JWT usando a python-jose 3.3.0.", [])
    estado["resultado"]["decisao"] = "Instalar a python-jose 3.5.0 e implementar a emissão do comprovante."
    estado["resultado"]["consequencias"] = ["A versão 3.5.0 da biblioteca python-jose foi verificada e não possui vulnerabilidades com CVSS >= 7.0."]
    adr = conferir_dependencias(estado)["resultado"]
    desmentido = [c for c in adr["consequencias"] if c.startswith("A python-jose 3.5.0, citada neste ADR,")]
    assert len(desmentido) == 1 and "desmentido pela base OSV" in desmentido[0] and "9.3" in desmentido[0]
    origens = {(d["versao"], d["origem"]) for d in adr["dependencias_conferidas"]}
    assert origens == {("3.3.0", "demanda ou bibliotecas_novas"), ("3.5.0", "texto do ADR")}


def test_arquiteto_sem_biblioteca_citada_nao_muda_o_adr():
    from fabrica_agentica.agentes.arquiteto.agente import bibliotecas_citadas, conferir_dependencias

    assert conferir_dependencias(_estado_arquiteto("Quero cancelar uma cobrança em até 2 dias, conforme o MAN-04.", [])) == {}
    assert bibliotecas_citadas("Python 3.12, meta de 2 segundos, ADR-004 e sprint 12") == []


def test_arquiteto_com_osv_fora_do_ar_registra_que_nao_conferiu(monkeypatch):
    from fabrica_agentica.agentes.arquiteto import agente
    from fabrica_agentica.ferramentas import apis

    def fora(*_):
        raise apis.ErroAPIExterna("OSV fora do ar")

    monkeypatch.setattr(apis, "consultar_vulnerabilidades", fora)
    adr = agente.conferir_dependencias(_estado_arquiteto("usando a pyjwt 2.8.0", []))["resultado"]
    assert adr["dependencias_conferidas"] == [{"pacote": "pyjwt", "versao": "2.8.0", "conferida": False}] and adr["consequencias"] == ["c1"]


def test_arquiteto_tem_a_ferramenta_de_vulnerabilidade_na_lista_de_permissao():
    from fabrica_agentica.grafo.guardrails import FERRAMENTAS_PERMITIDAS

    assert "consultar_vulnerabilidades" in FERRAMENTAS_PERMITIDAS["arquiteto"]


# ------------------------------------------------------------------ F7.6: chamada de ferramenta repetida no especialista
class _ModeloRoteirizado:
    """Modelo falso: devolve as rodadas de chamadas do roteiro, uma por invocação, e depois uma resposta sem chamadas."""

    def __init__(self, rodadas: list[list[str]]):
        self.rodadas, self.invocacoes = rodadas, 0

    def bind_tools(self, _ferramentas):
        return self

    def invoke(self, _mensagens):
        from langchain_core.messages import AIMessage

        self.invocacoes += 1
        if self.invocacoes > len(self.rodadas):
            return AIMessage(content="pronto")
        nomes = self.rodadas[self.invocacoes - 1]
        return AIMessage(content="", tool_calls=[{"name": n, "args": {}, "id": f"c{self.invocacoes}-{i}"} for i, n in enumerate(nomes)])

    def with_structured_output(self, esquema, method=None):
        from langchain_core.runnables import RunnableLambda

        return RunnableLambda(lambda _: esquema(execucoes=0))


def _qa_falso(monkeypatch, rodadas: list[list[str]]):
    from langchain_core.tools import tool
    from pydantic import BaseModel

    from fabrica_agentica.agentes.base import especialista
    from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill

    contagem = {"executar_testes_sandbox": 0, "escrever_teste_qa": 0}

    @tool
    def executar_testes_sandbox() -> str:
        """Executa a suíte."""
        contagem["executar_testes_sandbox"] += 1
        return '{"passaram": 8, "falharam": 1}'

    @tool
    def escrever_teste_qa() -> str:
        """Escreve um teste."""
        contagem["escrever_teste_qa"] += 1
        return "ok"

    class Parecer(BaseModel):
        execucoes: int

    modelo = _ModeloRoteirizado(rodadas)
    monkeypatch.setattr(especialista, "criar_llm", lambda *a, **k: modelo)
    cartao = CartaoAgente(nome="qa", titulo="QA", descricao="d", skills=[Skill(id="executar_testes", nome="n", descricao="d")], secao_quadro="pareceres")
    grafo = especialista.construir_especialista(cartao, "sistema", [executar_testes_sandbox, escrever_teste_qa], Parecer).compile()
    final = grafo.invoke({"tarefa": {"demanda_id": "d1", "skill": "executar_testes", "entradas": {}}})
    return contagem, modelo, final


def test_rodada_repetida_nao_executa_e_quem_insiste_vai_para_a_entrega(monkeypatch):
    rodadas = [["executar_testes_sandbox"]] * 6  # o caso real da F7.6: a mesma suíte de novo e de novo
    contagem, modelo, final = _qa_falso(monkeypatch, rodadas)
    assert contagem["executar_testes_sandbox"] == 1  # só a primeira rodou
    assert modelo.invocacoes == 3  # executa, recebe o aviso, insiste e vai para a entrega
    avisos = [m for m in final["messages"] if getattr(m, "type", "") == "tool" and str(m.content).startswith("CHAMADA REPETIDA")]
    assert len(avisos) == 1 and final["resultado"] == {"execucoes": 0}


def test_executar_escrever_executar_continua_permitido(monkeypatch):
    rodadas = [["executar_testes_sandbox"], ["escrever_teste_qa"], ["executar_testes_sandbox"], ["escrever_teste_qa"], ["executar_testes_sandbox"]]
    contagem, modelo, _ = _qa_falso(monkeypatch, rodadas)
    assert contagem == {"executar_testes_sandbox": 3, "escrever_teste_qa": 2} and modelo.invocacoes == 6


def test_rodada_com_chamada_nova_junto_da_repetida_executa(monkeypatch):
    contagem, _, _ = _qa_falso(monkeypatch, [["executar_testes_sandbox"], ["executar_testes_sandbox", "escrever_teste_qa"]])
    assert contagem == {"executar_testes_sandbox": 2, "escrever_teste_qa": 1}
