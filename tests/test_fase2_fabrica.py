"""Fase 2 da etapa 2: especialistas autônomos, transporte local/A2A e o Tech Lead como supervisor.

Modo demonstração (conftest.py) e um repositório sandbox falso em pasta temporária: sem chave, sem rede.
"""

import subprocess
import uuid

import pytest
from langgraph.checkpoint.memory import InMemorySaver

DEMANDA_PAGAFACIL = "Quero um endpoint para estornar pagamentos pagos no PagaFacil."
APROVACOES = {"aprovacao_plano": {"decisao": "aprovar", "responsavel": "pytest"},
              "autorizacao_entrega": {"decisao": "autorizar", "responsavel": "pytest"}}


def ate_o_fim(fabrica, thread, mensagem=None, resultado=None):
    """Responde às aprovações H1 e H2 como uma pessoa faria e para em qualquer outra pausa (pergunta, escalonamento)."""
    r = resultado if resultado is not None else fabrica.enviar(mensagem, thread)
    while r.get("pendente") and r["pendente"].get("tipo") in APROVACOES:
        r = fabrica.responder(thread, APROVACOES[r["pendente"]["tipo"]])
    return r


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture()
def sandbox_falso(tmp_path, monkeypatch):
    """Repositório com a estrutura do sandbox (pagafacil/app e tests), espelhado como bare em tmp."""
    from fabrica_agentica.ferramentas import repositorio

    origem = tmp_path / "origem"
    (origem / "pagafacil" / "app").mkdir(parents=True)
    (origem / "pagafacil" / "tests").mkdir()
    (origem / "pagafacil" / "app" / "main.py").write_text('"""API."""\n', encoding="utf-8")
    (origem / "README.md").write_text("sandbox\n", encoding="utf-8")
    _git("init", "-q", "-b", "main", cwd=origem)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "add", "-A", cwd=origem)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init", cwd=origem)
    espelho = tmp_path / "espelho.git"
    _git("clone", "-q", "--bare", str(origem), str(espelho), cwd=tmp_path)
    monkeypatch.setenv("FABRICA_SANDBOX_ESPELHO", str(espelho))
    monkeypatch.setattr(repositorio, "RAIZ_WORKSPACES", tmp_path / "workspaces")
    return tmp_path


@pytest.fixture()
def fabrica(sandbox_falso, banco_temporario, monkeypatch):
    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.entrega import agente as entrega
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    monkeypatch.setattr(entrega, "CAMINHO_LOGS", sandbox_falso / "logs")

    return Fabrica(transporte=TransporteLocal(checkpointer=InMemorySaver()), checkpointer=InMemorySaver())


# ------------------------------------------------------------------ cartões, contrato e grafos dos especialistas
def test_cada_especialista_tem_cartao_e_grafo_proprio():
    from fabrica_agentica.a2a.transporte import ESPECIALISTAS, modulo_do_agente
    from fabrica_agentica.grafo.estado import PERMISSOES

    for nome in ESPECIALISTAS:
        modulo = modulo_do_agente(nome)
        assert modulo.CARTAO.nome == nome and modulo.CARTAO.skills
        assert nome in PERMISSOES[modulo.CARTAO.secao_quadro]  # escreve só na própria seção
        nos = set(modulo.grafo.get_graph().nodes)
        if nome == "entrega":  # agente determinístico: sem LLM, com a verificação da autorização humana
            assert {"receber_tarefa", "verificar_autorizacao", "publicar_codigo", "registrar_backlog"} <= nos
            continue
        assert {"receber_tarefa", "entregar"} <= nos and ("raciocinar" in nos) == bool(modulo.construir().nodes.get("ferramentas"))


def test_contexto_a2a_e_uuid_estavel_por_demanda_e_agente():
    from fabrica_agentica.agentes.base.contrato import contexto_a2a

    a = contexto_a2a("d1", "requisitos")
    assert a == contexto_a2a("d1", "requisitos") and a != contexto_a2a("d1", "arquiteto")
    uuid.UUID(a)


def test_requisitos_pede_o_projeto_e_retoma(banco_temporario):
    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import TarefaA2A

    t = TransporteLocal(checkpointer=InMemorySaver())
    tarefa = TarefaA2A(demanda_id="d-pdf", skill="especificar_demanda", entradas={"demanda": {"texto": "Quero exportar relatórios em PDF."}})
    pedido = t.enviar("requisitos", "Especifique a demanda.", tarefa)
    assert pedido.estado == "input-required" and "projeto" in pedido.pergunta
    pronto = t.retomar("requisitos", "AppCampo", context_id=pedido.context_id)
    assert pronto.estado == "completed" and pronto.artefato["projeto"] == "AppCampo" and pronto.artefato["plano"]["historias"]


def test_gerador_commita_numa_branch_e_confere_os_arquivos_no_git(sandbox_falso, banco_temporario):
    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import TarefaA2A
    from fabrica_agentica.ferramentas import repositorio

    especificacao = {"projeto": "PagaFacil", "plano": {"historias": [{"titulo": "Como operador, quero estornar um pagamento, para devolver o valor"}]}}
    tarefa = TarefaA2A(demanda_id="d-estorno", skill="implementar_spec",
                       entradas={"demanda": {"texto": DEMANDA_PAGAFACIL, "projeto": "PagaFacil"}, "especificacao": especificacao})
    r = TransporteLocal(checkpointer=InMemorySaver()).enviar("gerador", "Implemente.", tarefa)
    assert r.estado == "completed"
    codigo = r.artefato
    assert codigo["branch"].startswith("feat/d") and "estornar" in codigo["branch"] and codigo["commit"]
    assert codigo["arquivos_alterados"] and all(a.startswith("pagafacil/") for a in codigo["arquivos_alterados"])
    ws = repositorio.caminho_workspace("d-estorno")
    assert sandbox_falso in ws.parents and (ws / codigo["arquivos_alterados"][0]).exists()


def test_gerador_recusa_projeto_sem_repositorio(sandbox_falso, banco_temporario):
    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import TarefaA2A

    tarefa = TarefaA2A(demanda_id="d-app", skill="implementar_spec", entradas={"demanda": {"texto": "x", "projeto": "AppCampo"}})
    r = TransporteLocal(checkpointer=InMemorySaver()).enviar("gerador", "Implemente.", tarefa)
    assert r.estado == "failed" and "não tem repositório" in r.erro


def test_ferramentas_de_escrita_nao_saem_do_workspace(sandbox_falso):
    from fabrica_agentica.ferramentas import repositorio

    ws = repositorio.preparar_workspace("d-seg", "feat/dseg-teste")
    for proibido in ("../fora.txt", ".git/config", "/etc/passwd"):
        with pytest.raises(repositorio.AcessoNegado):
            repositorio.resolver(ws, proibido)
    tarefa = {"demanda_id": "d-seg"}
    resposta = repositorio.escrever_arquivo_workspace.func(caminho="../../fora.txt", conteudo="x", tarefa=tarefa)
    assert resposta.startswith("Acesso negado")


# ------------------------------------------------------------------ supervisor
def test_supervisor_delega_aos_quatro_especialistas_e_compoe(fabrica):
    r = ate_o_fim(fabrica, "t-fluxo", DEMANDA_PAGAFACIL)
    # fases 3 a 5: o código passa pela qualidade (Revisor, QA e Segurança em paralelo); a versão demo do Gerador traz um
    # erro de lint na 1ª iteração, corrigido na 2ª; aprovado, segue para a Documentação
    assert [x["decisao"] for x in r["rotas"]] == ["requisitos", "arquiteto", "estimador", "aprovacao_plano", "gerador", "qualidade",
                                                  "gerador", "qualidade", "documentacao", "avaliador_auditor", "autorizacao_entrega",
                                                  "entrega", "concluir"]
    q = r["quadro"]
    assert all(q[s] for s in ("demanda", "triagem", "especificacao", "arquitetura", "estimativa", "codigo"))
    from fabrica_agentica.grafo.estado import PERMISSOES

    assert all(h["autor"] in PERMISSOES[h["secao"]] or "*" in PERMISSOES[h["secao"]] for h in q["historico"])
    agentes = [c["agente"] for c in q["custos"]]
    assert agentes[:4] == ["requisitos", "arquiteto", "estimador", "gerador"] and sorted(agentes[4:7]) == ["qa", "revisor", "seguranca"]
    assert agentes[7] == "gerador" and sorted(agentes[8:11]) == ["qa", "revisor", "seguranca"]
    assert agentes[11:] == ["documentacao", "avaliador_auditor", "entrega"] and r["saida"]["status"] == "entregue"
    assert q["codigo"]["branch"] in r["resposta"] and "Especificação (Requisitos)" in r["resposta"]


def test_supervisor_repassa_pergunta_do_especialista_e_retoma(fabrica):
    r = fabrica.enviar("Quero exportar relatórios em PDF.", "t-pergunta")
    assert r["pendente"]["tipo"] == "pergunta_de_especialista" and r["pendente"]["agente"] == "requisitos"
    r = fabrica.responder("t-pergunta", "AppCampo")
    assert r["quadro"]["especificacao"]["projeto"] == "AppCampo"
    assert "gerador" not in [x["decisao"] for x in r["rotas"]]  # AppCampo não tem repositório


def test_consulta_vai_ao_tech_lead_react(fabrica):
    r = fabrica.enviar("Qual o saldo de pontos da sprint 13 do Portal?", "t-consulta")
    assert "14" in r["resposta"] and not r["rotas"]


def test_agent_router_corrige_escolha_nao_executavel(fabrica, monkeypatch):
    from fabrica_agentica.agentes.tech_lead import supervisor
    from fabrica_agentica.demo import roteiro

    original = roteiro.ESTRUTURADORES["DecisaoRoteamento"]
    chamadas = {"n": 0}

    def primeiro_errado(texto):
        chamadas["n"] += 1
        return {"proximo": "gerador", "skill": "implementar_spec", "justificativa": "teste"} if chamadas["n"] == 1 else original(texto)

    monkeypatch.setitem(roteiro.ESTRUTURADORES, "DecisaoRoteamento", primeiro_errado)
    r = fabrica.enviar(DEMANDA_PAGAFACIL, "t-router")
    primeira = r["rotas"][0]
    assert primeira["sugerido"] == "gerador" and primeira["decisao"] == "requisitos" and primeira["corrigida"]
    sem_codigo = {"preenchidas": [], "ja_atuaram": [], "tem_repositorio": True, "iteracao": 0, "limite_iteracoes": 3,
                  "codigo_revisado": False, "decisao_consenso": None, "codigo_aprovado": None, "documentado": False, "aceito_com_ressalvas": False,
                  "plano": None, "auditado": False, "entrega_autorizada": None, "entregue": False}
    assert not supervisor.executavel("concluir", sem_codigo) and not supervisor.executavel("gerador", sem_codigo)
    assert supervisor.executavel("concluir", sem_codigo | {"plano": "rejeitar"}) and supervisor.executavel("concluir", sem_codigo | {"entregue": True})


# ------------------------------------------------------------------ transporte A2A (conversão das respostas)
def test_transporte_a2a_converte_estados_da_tarefa():
    from fabrica_agentica.a2a.transporte import TransporteA2A

    t = TransporteA2A(base_url="http://exemplo")
    concluida = {"result": {"id": "c:t1", "status": {"state": "completed"}, "artifacts": [{"parts": [{"kind": "text", "text": '{"projeto": "PagaFacil"}'}]}]}}
    pedido = {"result": {"id": "c:t2", "status": {"state": "input-required"},
                         "artifacts": [{"parts": [{"kind": "data", "data": {"id": "i1", "value": {"pergunta": "Qual projeto?"}}}]}]}}
    erro = {"error": {"code": -32603, "message": "Internal server error"}}
    assert t._converter("requisitos", "c", concluida, 0).artefato == {"projeto": "PagaFacil"}
    p = t._converter("requisitos", "c", pedido, 0)
    assert p.estado == "input-required" and p.pergunta == "Qual projeto?" and p.task_id == "c:t2"
    assert t._converter("requisitos", "c", erro, 0).estado == "failed"
