"""Fase 1 da etapa 2: Tech Lead como StateGraph explícito, histórico, Plan-and-Execute e Blackboard.

Tudo em modo demonstração (ver conftest.py): sem chave, sem rede e sem custo.
"""

import sqlite3

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

PLANEJAR = "Quero login com Google no projeto Portal usando authlib."


@pytest.fixture()
def tech_lead(tmp_path, banco_temporario):
    from fabrica_agentica.agentes.tech_lead.grafo import TechLeadGrafo, abrir_checkpointer

    return TechLeadGrafo(checkpointer=abrir_checkpointer(tmp_path / "cp.db"))


def _contar_historias(banco) -> int:
    return sqlite3.connect(banco).execute("SELECT COUNT(*) FROM historias").fetchone()[0]


# ------------------------------------------------------------------ estrutura do grafo
def test_grafo_tem_os_nos_e_usa_tools_condition():
    from fabrica_agentica.agentes.tech_lead.grafo import construir_grafo

    desenho = construir_grafo().compile().get_graph()
    assert {"aparar_historico", "primeira_chamada", "raciocinar", "portao_aprovacao", "ferramentas"} <= set(desenho.nodes)
    arestas = {(a.source, a.target) for a in desenho.edges}
    assert ("raciocinar", "portao_aprovacao") in arestas and ("raciocinar", "__end__") in arestas
    assert ("ferramentas", "raciocinar") in arestas


def test_react_no_grafo_responde_com_ferramenta(tech_lead):
    r = tech_lead.invocar("Qual o saldo de pontos da sprint 13 do Portal?", "t-cap")
    assert [p["ferramenta"] for p in r["passos"]] == ["calcular_capacidade_sprint"]
    assert "14" in r["resposta"] and r["chamadas_llm"] == 2


# ------------------------------------------------------------------ persistência
def test_conversa_retomada_em_outra_instancia(tmp_path, banco_temporario):
    from fabrica_agentica.agentes.tech_lead.grafo import TechLeadGrafo, abrir_checkpointer

    TechLeadGrafo(checkpointer=abrir_checkpointer(tmp_path / "cp.db")).invocar("Qual o saldo da sprint 13 do Portal?", "t-ret")
    depois = TechLeadGrafo(checkpointer=abrir_checkpointer(tmp_path / "cp.db"))  # simula outro processo
    mensagens = depois.mensagens("t-ret")
    assert mensagens and isinstance(mensagens[0], HumanMessage) and "sprint 13" in mensagens[0].content
    assert depois.mensagens("outra-thread") == []


# ------------------------------------------------------------------ aprovação humana (interrupt e resume)
def _pedir_registro(tech_lead, thread):
    tech_lead.invocar(PLANEJAR, thread, intencao="planejar_demanda", entidades={"projeto": "Portal"})
    r = tech_lead.invocar("Pode registrar esse plano no backlog.", thread)
    assert r["pendente"] and r["pendente"]["requisicao"]["action_requests"][0]["name"] == "registrar_no_backlog"
    assert r["resposta"] == ""
    return r


def test_registro_pausa_e_so_grava_apos_aprovar(tech_lead, banco_temporario):
    antes = _contar_historias(banco_temporario)
    _pedir_registro(tech_lead, "t-ok")
    assert _contar_historias(banco_temporario) == antes  # pausado: nada gravado
    r = tech_lead.decidir("t-ok", aprovar=True)
    assert [p["ferramenta"] for p in r["passos"]] == ["registrar_no_backlog"]
    assert _contar_historias(banco_temporario) > antes and not r["pendente"]


def test_registro_rejeitado_nao_grava(tech_lead, banco_temporario):
    antes = _contar_historias(banco_temporario)
    _pedir_registro(tech_lead, "t-rej")
    r = tech_lead.decidir("t-rej", aprovar=False, motivo="Ainda vamos revisar as estimativas.")
    assert _contar_historias(banco_temporario) == antes and not r["pendente"]
    assert any(isinstance(m, ToolMessage) and "rejeitado" in m.content for m in tech_lead.mensagens("t-rej"))


def test_registro_editado_usa_os_argumentos_da_pessoa(tech_lead, banco_temporario):
    pedido = _pedir_registro(tech_lead, "t-edit")
    argumentos = dict(pedido["pendente"]["requisicao"]["action_requests"][0]["args"], abrir_issues=False)
    r = tech_lead.decidir("t-edit", aprovar=True, argumentos_editados=argumentos)
    import json

    resultado = json.loads(r["passos"][0]["observacao"])
    assert resultado["historias_criadas"] and resultado["issues"] == []


# ------------------------------------------------------------------ histórico: filtering, trimming, merging
def _turno(i: int, com_ferramenta: bool = True) -> list:
    msgs = [HumanMessage(content=f"pergunta {i}", id=f"h{i}")]
    if com_ferramenta:
        msgs += [AIMessage(content="", tool_calls=[{"name": "x", "args": {}, "id": f"c{i}"}], id=f"a{i}"),
                 ToolMessage(content="resultado " * 200, tool_call_id=f"c{i}", name="x", id=f"t{i}")]
    return msgs + [AIMessage(content=f"resposta {i}", id=f"r{i}")]


def test_filtering_remove_so_passos_de_turnos_antigos():
    from fabrica_agentica.agentes.tech_lead.historico import filtrar_passos_antigos

    mensagens = _turno(1) + _turno(2) + _turno(3)
    removidas = {r.id for r in filtrar_passos_antigos(mensagens, turnos_inteiros=2)}
    assert removidas == {"a1", "t1"}  # turnos 2 e 3 ficam inteiros; pergunta e resposta do 1 ficam


def test_trimming_respeita_orcamento_e_comeca_em_humano():
    from langchain_core.messages.utils import count_tokens_approximately

    from fabrica_agentica.agentes.tech_lead.historico import contexto_para_modelo

    mensagens = [m for i in range(1, 9) for m in _turno(i)]
    visao = contexto_para_modelo(mensagens, orcamento_tokens=1200)
    assert isinstance(visao[0], HumanMessage) and count_tokens_approximately(visao) <= 1200
    assert visao[-1].content == "resposta 8" and len(visao) < len(mensagens)


def test_merging_junta_humanos_seguidos_e_turno_grande_nao_some():
    from fabrica_agentica.agentes.tech_lead.historico import contexto_para_modelo

    seguidos = [HumanMessage(content="primeiro"), HumanMessage(content="segundo"), AIMessage(content="ok")]
    assert len(contexto_para_modelo(seguidos)) == 2
    enorme = _turno(1)  # um só turno maior que o orçamento
    assert isinstance(contexto_para_modelo(enorme, orcamento_tokens=50)[0], HumanMessage)


# ------------------------------------------------------------------ ordem de chamada fixa e Plan-and-Execute
def test_primeira_chamada_fixa_economiza_uma_chamada_ao_modelo(tmp_path, banco_temporario):
    from fabrica_agentica.agentes.tech_lead.grafo import TechLeadGrafo, abrir_checkpointer

    livre = TechLeadGrafo(checkpointer=abrir_checkpointer(tmp_path / "a.db"))
    fixa = TechLeadGrafo(checkpointer=abrir_checkpointer(tmp_path / "b.db"), primeira_chamada_fixa=True)
    kwargs = {"intencao": "planejar_demanda", "entidades": {"projeto": "Portal"}}
    r_livre, r_fixa = livre.invocar(PLANEJAR, "t", **kwargs), fixa.invocar(PLANEJAR, "t", **kwargs)
    assert r_fixa["passos"][0]["ferramenta"] == "calcular_capacidade_sprint"
    assert r_fixa["chamadas_llm"] < r_livre["chamadas_llm"] and r_fixa["resposta"]


def test_plan_and_execute_planeja_executa_e_responde(banco_temporario):
    from fabrica_agentica.agentes.tech_lead.plan_execute import construir_plan_execute, responder

    assert {"planejar", "executar_passo", "replanejar"} <= set(construir_plan_execute().compile().get_graph().nodes)
    r = responder("Qual o saldo de pontos da sprint 13 do Portal?")
    assert r["plano_executado"] and "calcular_capacidade_sprint" in [p["ferramenta"] for p in r["passos"]]
    assert "14" in r["resposta"]


# ------------------------------------------------------------------ Blackboard
def test_quadro_grava_com_permissao_e_recusa_fora_da_secao():
    from fabrica_agentica.grafo.estado import EscritaNaoPermitida, EscritaQuadro, escrever_no_quadro, fatia_para, ler_quadro

    q = escrever_no_quadro(None, EscritaQuadro(autor="tech_lead", secao="demanda", valor={"texto": "login com Google"}))
    q = escrever_no_quadro(q, [EscritaQuadro(autor="revisor", secao="pareceres.revisor", valor={"aprovado": False}),
                               EscritaQuadro(autor="qa", secao="custos", valor={"tokens": 10}),
                               EscritaQuadro(autor="revisor", secao="custos", valor={"tokens": 5})])
    q = ler_quadro(q)
    assert q.pareceres["revisor"] == {"aprovado": False} and len(q.custos) == 2
    assert [h.autor for h in q.historico] == ["tech_lead", "revisor", "qa", "revisor"]
    with pytest.raises(EscritaNaoPermitida):
        escrever_no_quadro(q, EscritaQuadro(autor="gerador", secao="pareceres.revisor", valor={"aprovado": True}))
    with pytest.raises(EscritaNaoPermitida):
        escrever_no_quadro(q, EscritaQuadro(autor="tech_lead", secao="aprovacoes", valor={"ok": True}))
    assert fatia_para(q, "requisitos") == {"demanda": {"texto": "login com Google"}}


def test_quadro_funciona_como_estado_de_um_stategraph():
    from langgraph.graph import END, START, StateGraph

    from fabrica_agentica.grafo.estado import EscritaQuadro, EstadoFabrica, QuadroFabrica

    g = StateGraph(EstadoFabrica)
    g.add_node("triagem", lambda s: {"quadro": EscritaQuadro(autor="tech_lead", secao="triagem", valor={"duplicada": False})})
    g.add_node("requisitos", lambda s: {"quadro": EscritaQuadro(autor="requisitos", secao="especificacao", valor={"historias": 3})})
    g.add_edge(START, "triagem")
    g.add_edge("triagem", "requisitos")
    g.add_edge("requisitos", END)
    final = g.compile().invoke({"messages": [], "quadro": QuadroFabrica()})
    assert final["quadro"]["triagem"] == {"duplicada": False} and final["quadro"]["especificacao"] == {"historias": 3}


# ------------------------------------------------------------------ integração com o agente da etapa 1
def test_integrador_com_motor_grafo(tmp_path, monkeypatch, banco_temporario):
    from fabrica_agentica.agentes.tech_lead import grafo
    from fabrica_agentica.memoria import historico, longo_prazo

    monkeypatch.setattr(historico, "CAMINHO_HISTORICO", tmp_path / "h.db")
    monkeypatch.setattr(longo_prazo, "CAMINHO_MEMORIA", tmp_path / "m.db")
    monkeypatch.setattr(grafo, "CAMINHO_CHECKPOINTS", tmp_path / "cp.db")
    from fabrica_agentica.agentes.integrador import TechLeadAgentico

    agente = TechLeadAgentico(usuario="pytest-grafo", motor="grafo", gravar_memorias=False)
    turno = agente.conversar("Qual o saldo de pontos da sprint 13 do Portal?")
    assert "calcular_capacidade_sprint" in turno.ferramentas and "14" in turno.resposta
    assert turno.verificacao is not None and turno.verificacao.aprovado
