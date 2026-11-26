"""Fase 3 da etapa 2: Revisor, laço de reflexão Gerador ↔ Revisor, escalonamento e streaming (modo demo)."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from tests.test_fase2_fabrica import APROVACOES, DEMANDA_PAGAFACIL, ate_o_fim, fabrica, sandbox_falso  # noqa: F401  (fixtures)


def _situacao(**sobrescritas):
    base = {"preenchidas": ["especificacao", "arquitetura", "estimativa"], "ja_atuaram": ["requisitos", "arquiteto", "estimador"],
            "tem_repositorio": True, "iteracao": 0, "limite_iteracoes": 3, "codigo_revisado": False, "decisao_consenso": None,
            "codigo_aprovado": None, "documentado": False, "aceito_com_ressalvas": False, "plano": "aprovar", "auditado": False,
            "entrega_autorizada": None, "entregue": False}
    return base | sobrescritas


def test_guardrails_do_roteador():
    from fabrica_agentica.agentes.tech_lead.supervisor import executavel, precisa_escalar, proximo_padrao

    s = _situacao()
    assert proximo_padrao(s) == "gerador" and not executavel("qualidade", s)
    com_codigo = _situacao(preenchidas=["especificacao", "arquitetura", "estimativa", "codigo"], ja_atuaram=[*s["ja_atuaram"], "gerador"], iteracao=1)
    assert not executavel("concluir", com_codigo) and proximo_padrao(com_codigo) == "qualidade"  # não conclui sem a qualidade
    ajustar = com_codigo | {"codigo_revisado": True, "decisao_consenso": "ajustar", "codigo_aprovado": False}
    assert executavel("gerador", ajustar) and not executavel("concluir", ajustar) and not executavel("documentacao", ajustar)
    assert precisa_escalar(ajustar | {"iteracao": 3}) and precisa_escalar(com_codigo | {"codigo_revisado": True, "decisao_consenso": "indeciso"})
    aprovado = com_codigo | {"codigo_revisado": True, "decisao_consenso": "aprovar", "codigo_aprovado": True}
    assert proximo_padrao(aprovado) == "documentacao" and not executavel("concluir", aprovado)  # documenta antes de concluir
    documentado = aprovado | {"documentado": True}
    assert proximo_padrao(documentado) == "avaliador_auditor" and not executavel("concluir", documentado)  # audita antes de entregar
    assert proximo_padrao(documentado | {"auditado": True}) == "autorizacao_entrega"
    assert proximo_padrao(documentado | {"auditado": True, "entrega_autorizada": "autorizar"}) == "entrega"
    assert executavel("concluir", documentado | {"entregue": True})
    assert not executavel("gerador", s | {"plano": None}) and proximo_padrao(s | {"plano": None}) == "aprovacao_plano"  # H1 antes do código


def test_revisor_reprova_pelo_lint_mesmo_quando_o_modelo_aprova(sandbox_falso, banco_temporario):
    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import TarefaA2A

    t = TransporteLocal(checkpointer=InMemorySaver())
    especificacao = {"projeto": "PagaFacil", "plano": {"historias": [{"titulo": "Como operador, quero estornar um pagamento, para devolver o valor"}]}}
    entradas = {"demanda": {"texto": DEMANDA_PAGAFACIL, "projeto": "PagaFacil"}, "especificacao": especificacao, "iteracao": 1}
    codigo = t.enviar("gerador", "Implemente.", TarefaA2A(demanda_id="d-rev", skill="implementar_spec", entradas=entradas)).artefato
    parecer = t.enviar("revisor", "Revise.", TarefaA2A(demanda_id="d-rev", skill="revisar_diff", entradas={**entradas, "codigo": codigo})).artefato
    assert parecer["aprovado"] is False and parecer["aprovacao_corrigida_pelo_lint"] is True
    assert parecer["lint"]["erros"] >= 1 and any(a["regra"].startswith("ruff F401") for a in parecer["achados"])


def test_laco_de_reflexao_converge_na_segunda_iteracao(fabrica):
    r = ate_o_fim(fabrica, "t-laco", DEMANDA_PAGAFACIL)
    qualidade = "revisar_diff+executar_testes+auditar_seguranca"
    assert [(x["decisao"], x["skill"]) for x in r["rotas"]][3:] == [
        ("aprovacao_plano", "interrupt"), ("gerador", "implementar_spec"), ("qualidade", qualidade), ("gerador", "aplicar_ajustes"),
        ("qualidade", qualidade), ("documentacao", "documentar_entrega"), ("avaliador_auditor", "auditar_fidelidade"),
        ("autorizacao_entrega", "interrupt"), ("entrega", "abrir_pr"), ("concluir", "")]
    revisoes = fabrica.estado("t-laco")["revisoes"]
    assert [(v["iteracao"], v["aprovado"]) for v in revisoes] == [(1, False), (2, True)]
    assert revisoes[0]["bloqueantes"] >= 1 and revisoes[1]["bloqueantes"] == 0
    assert "aprovado na iteração 2" in r["resposta"]


@pytest.fixture()
def gerador_que_nao_corrige(monkeypatch):
    from fabrica_agentica.agentes.gerador import agente as gerador

    original = gerador._implementar_demo
    monkeypatch.setattr(gerador, "_implementar_demo", lambda ws, pasta, esp, ajustar=False: original(ws, pasta, esp, ajustar=False))


def test_escala_ao_humano_depois_de_tres_iteracoes(fabrica, gerador_que_nao_corrige):
    r = ate_o_fim(fabrica, "t-escala", DEMANDA_PAGAFACIL)
    assert r["pendente"]["tipo"] == "escalonamento" and r["pendente"]["bloqueantes"]
    assert [x["decisao"] for x in r["rotas"]].count("gerador") == 3 and r["rotas"][-1]["decisao"] == "escalar"

    r = fabrica.responder("t-escala", {"escolha": "mais_uma_iteracao"})  # a pessoa concede mais uma rodada
    assert r["pendente"]["tipo"] == "escalonamento" and [x["decisao"] for x in r["rotas"]].count("gerador") == 4

    r = ate_o_fim(fabrica, "t-escala", resultado=fabrica.responder("t-escala", "aceitar"))  # aceitar segue para documentação e entrega
    assert not r["pendente"] and "a pessoa escolheu \"aceitar\"" in r["resposta"]
    assert {"tipo": "escalonamento", "escolha": "aceitar", "iteracao": 4} in r["quadro"]["aprovacoes"]


def test_roteador_nao_conclui_sem_revisao(fabrica, monkeypatch):
    from fabrica_agentica.agentes.tech_lead import supervisor
    from fabrica_agentica.demo import roteiro

    original = roteiro.ESTRUTURADORES["DecisaoRoteamento"]

    def conclui_cedo(texto):
        resposta = original(texto)
        return {**resposta, "proximo": "concluir", "skill": ""} if resposta["proximo"] == "qualidade" else resposta

    monkeypatch.setitem(roteiro.ESTRUTURADORES, "DecisaoRoteamento", conclui_cedo)
    r = ate_o_fim(fabrica, "t-cedo", DEMANDA_PAGAFACIL)
    corrigidas = [x for x in r["rotas"] if x["corrigida"]]
    assert corrigidas and all(x["sugerido"] == "concluir" and x["decisao"] == "qualidade" for x in corrigidas)
    assert supervisor.LIMITE_ITERACOES == 3


def test_streaming_mostra_supervisor_e_especialistas(fabrica):
    eventos = list(fabrica.transmitir("t-stream", mensagem=DEMANDA_PAGAFACIL))
    while eventos[-1][1].get("pendente"):  # retoma o stream depois de cada aprovação humana
        eventos += list(fabrica.transmitir("t-stream", resposta=APROVACOES[eventos[-1][1]["pendente"]["tipo"]]))
    tipos = {tipo for tipo, _ in eventos}
    assert tipos == {"supervisor", "especialista", "fim"} and eventos[-1][0] == "fim"
    roteamentos = [ev["detalhe"] for tipo, ev in eventos if tipo == "supervisor" and ev["titulo"] == "Agent Router"]
    assert roteamentos[0].startswith("→ requisitos") and roteamentos[-1] == "→ concluir"
    assert any(ev["agente"] == "revisor" and "artefato pronto" in ev["detalhe"] for tipo, ev in eventos if tipo == "especialista")
    assert eventos[-1][1]["resposta"].startswith("**Demanda**")


def test_ajuste_recebe_os_achados_no_texto_e_recusa_tarefa_sem_parecer(fabrica, sandbox_falso, banco_temporario):
    """Defeito achado na execução real: o Gerador disse que o parecer não veio. Agora os achados vão também no
    texto da instrução, e um ajuste sem parecer falha explicitamente."""
    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import TarefaA2A

    instrucoes = []
    original = TransporteLocal.enviar

    def espiao(self, agente, instrucao, tarefa, **kw):
        if agente == "gerador":
            instrucoes.append((tarefa.skill, instrucao))
        return original(self, agente, instrucao, tarefa, **kw)

    TransporteLocal.enviar = espiao
    try:
        ate_o_fim(fabrica, "t-instrucao", DEMANDA_PAGAFACIL)
    finally:
        TransporteLocal.enviar = original
    ajuste = [texto for skill, texto in instrucoes if skill == "aplicar_ajustes"][0]
    assert "ACHADOS A CORRIGIR" in ajuste and "[Revisor/bloqueante]" in ajuste and "ruff F401" in ajuste and "CONSENSO DA QUALIDADE" in ajuste

    vazia = TarefaA2A(demanda_id="d-vazia", skill="aplicar_ajustes", entradas={"demanda": {"texto": "x", "projeto": "PagaFacil"}})
    r = TransporteLocal(checkpointer=InMemorySaver()).enviar("gerador", "Ajuste.", vazia)
    assert r.estado == "failed" and "sem a crítica da qualidade" in r.erro
