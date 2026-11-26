"""Fase 4 da etapa 2: QA e Segurança em paralelo com o Revisor, consenso ponderado e Documentação (modo demo)."""

import os
import textwrap

import pytest

from tests.test_fase2_fabrica import DEMANDA_PAGAFACIL, ate_o_fim, fabrica, sandbox_falso  # noqa: F401  (fixtures)


def _parecer(aprovado, confianca, **extra):
    return {"aprovado": aprovado, "confianca": confianca, **extra}


# ------------------------------------------------------------------ consenso ponderado
def test_consenso_votacao_ponderada_e_portoes_objetivos():
    from fabrica_agentica.grafo.consenso import calcular_consenso

    executou = {"execucao": {"executou": True}}
    todos_aprovam = {"qa": _parecer(True, 0.9, **executou), "revisor": _parecer(True, 0.8), "seguranca": _parecer(True, 0.8)}
    c = calcular_consenso(todos_aprovam, 1)
    assert c["decisao"] == "aprovar" and c["placar"] == round(0.4 * 0.9 + 0.35 * 0.8 + 0.25 * 0.8, 3)

    # divergência genuína: Revisor reprova com convicção, QA e Segurança aprovam com pouca -> indeciso (vai ao humano)
    divergente = {"qa": _parecer(True, 0.6, **executou), "revisor": _parecer(False, 1.0), "seguranca": _parecer(True, 0.4)}
    c = calcular_consenso(divergente, 1)
    assert c["decisao"] == "indeciso" and -0.2 < c["placar"] < 0.2

    # maioria clara contra
    contra = {"qa": _parecer(False, 0.9, **executou), "revisor": _parecer(False, 0.9), "seguranca": _parecer(True, 0.5)}
    assert calcular_consenso(contra, 1)["decisao"] == "ajustar" and not calcular_consenso(contra, 1)["portoes_objetivos"]
    # QA sem execução dos testes é portão objetivo
    assert "não executou" in calcular_consenso({**todos_aprovam, "qa": _parecer(True, 0.9)}, 1)["motivo"]

    # portões objetivos ignoram o placar: lint, teste da suíte falhando e veto da Segurança
    com_lint = {**todos_aprovam, "revisor": _parecer(True, 0.8, lint={"erros": 2})}
    assert calcular_consenso(com_lint, 1)["decisao"] == "ajustar"
    com_falha = {**todos_aprovam, "qa": _parecer(True, 0.9, execucao={"executou": True}, falhas_suite=[{"teste": "tests/test_x.py::t"}])}
    assert "teste(s) da suíte" in calcular_consenso(com_falha, 1)["motivo"]
    com_veto = {**todos_aprovam, "seguranca": _parecer(False, 1.0, veto=True, motivo_veto="1 segredo(s) exposto(s)")}
    assert "veto da Segurança" in calcular_consenso(com_veto, 1)["motivo"]

    # parecer ausente (agente falhou): não se aprova com voto faltando
    assert calcular_consenso({"qa": _parecer(True, 1.0, **executou), "revisor": _parecer(True, 1.0)}, 1)["decisao"] == "indeciso"


# ------------------------------------------------------------------ fluxo com fan-out, consenso e documentação
def test_tres_pareceres_na_mesma_rodada_e_documentacao_depois_da_aprovacao(fabrica):
    r = ate_o_fim(fabrica, "t-f4", DEMANDA_PAGAFACIL)
    estado = fabrica.estado("t-f4")
    decisoes = [(v["iteracao"], v["decisao"]) for v in estado["revisoes"]]
    assert decisoes == [(1, "ajustar"), (2, "aprovar")]
    assert "lint" in estado["revisoes"][0]["portoes"][0]
    q = r["quadro"]
    assert set(q["pareceres"]) == {"revisor", "qa", "seguranca"} and all(p["iteracao"] == 2 for p in q["pareceres"].values())
    assert q["pareceres"]["qa"]["execucao"]["executou"] and q["pareceres"]["qa"]["execucao"]["falharam"] == 0
    assert q["documentacao"]["commit"] and q["documentacao"]["arquivos_atualizados"] == ["pagafacil/CHANGELOG.md"]
    escritas = [(h["autor"], h["secao"]) for h in q["historico"]]
    assert escritas.index(("documentacao", "documentacao")) > max(i for i, e in enumerate(escritas) if e == ("tech_lead", "consenso"))


@pytest.fixture()
def gerador_com_defeito(monkeypatch):
    """Na 1ª iteração, o Gerador demo planta um defeito (escolhido pelo teste); no ajuste, entrega o código limpo."""
    from fabrica_agentica.agentes.gerador import agente as gerador

    original = gerador._implementar_demo
    defeito = {}

    def implementar(ws, pasta, especificacao, ajustar=False):
        original(ws, pasta, especificacao, ajustar=True)  # sem o erro de lint, para isolar o defeito plantado
        if not ajustar:
            (ws / pasta / defeito["arquivo"]).write_text(defeito["conteudo"], encoding="utf-8")

    monkeypatch.setattr(gerador, "_implementar_demo", implementar)
    return defeito


def test_segredo_no_codigo_vira_veto_da_seguranca(fabrica, gerador_com_defeito):
    gerador_com_defeito.update(arquivo="app/config_externa.py", conteudo='CHAVE_AWS = "AKIAABCDEFGHIJKLMNOP"\n')
    ate_o_fim(fabrica, "t-veto", DEMANDA_PAGAFACIL)
    primeira = fabrica.estado("t-veto")["revisoes"][0]
    assert primeira["decisao"] == "ajustar" and primeira["veto_seguranca"] and any("veto da Segurança" in p for p in primeira["portoes"])
    # o arquivo com a chave continua na branch (o Gerador demo não o apaga): o veto persiste e a demanda escala à pessoa
    assert all(v["veto_seguranca"] for v in fabrica.estado("t-veto")["revisoes"])


def test_seguranca_e_revisor_falham_fechado_sem_projeto(sandbox_falso, banco_temporario):
    from langgraph.checkpoint.memory import InMemorySaver

    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.base.contrato import TarefaA2A

    t = TransporteLocal(checkpointer=InMemorySaver())
    sem_projeto = TarefaA2A(demanda_id="d-sem", skill="auditar_seguranca", entradas={"codigo": {"arquivos_alterados": ["x.py"]}})
    seg = t.enviar("seguranca", "Audite.", sem_projeto).artefato
    rev = t.enviar("revisor", "Revise.", TarefaA2A(demanda_id="d-sem", skill="revisar_diff", entradas={})).artefato
    assert seg["aprovado"] is False and seg["verificacoes_executadas"] is False
    assert rev["aprovado"] is False and any(a["regra"] == "contrato" for a in rev["achados"])


def test_teste_falhando_na_suite_reprova_mesmo_com_votos_favoraveis(fabrica, gerador_com_defeito):
    gerador_com_defeito.update(arquivo="tests/test_regressao.py", conteudo=textwrap.dedent('''\
        def test_regressao() -> None:
            assert 1 + 1 == 3
        '''))
    ate_o_fim(fabrica, "t-teste", DEMANDA_PAGAFACIL)
    primeira = fabrica.estado("t-teste")["revisoes"][0]
    assert primeira["decisao"] == "ajustar" and primeira["testes"]["falharam"] == 1
    assert any("suíte do projeto falhando" in p for p in primeira["portoes"])


def test_divergencia_sem_maioria_escala_para_a_pessoa(fabrica, monkeypatch):
    from fabrica_agentica.agentes.gerador import agente as gerador
    from fabrica_agentica.demo import roteiro

    original = gerador._implementar_demo
    monkeypatch.setattr(gerador, "_implementar_demo", lambda ws, pasta, esp, ajustar=False: original(ws, pasta, esp, ajustar=True))
    revisor_contra = roteiro.ESTRUTURADORES["ParecerRevisao"]
    seguranca_fraca = roteiro.ESTRUTURADORES["ParecerSeguranca"]
    qa_morno = roteiro.ESTRUTURADORES["ParecerQA"]
    monkeypatch.setitem(roteiro.ESTRUTURADORES, "ParecerRevisao", lambda t: {**revisor_contra(t), "aprovado": False, "confianca": 1.0})
    monkeypatch.setitem(roteiro.ESTRUTURADORES, "ParecerSeguranca", lambda t: {**seguranca_fraca(t), "confianca": 0.4})
    monkeypatch.setitem(roteiro.ESTRUTURADORES, "ParecerQA", lambda t: {**qa_morno(t), "confianca": 0.6})
    r = ate_o_fim(fabrica, "t-indeciso", DEMANDA_PAGAFACIL)
    assert r["pendente"]["tipo"] == "escalonamento" and "indeciso" in r["pendente"]["motivo"]
    assert r["pendente"]["votos"]["revisor"]["contribuicao"] == -0.35
    r = ate_o_fim(fabrica, "t-indeciso", resultado=fabrica.responder("t-indeciso", "aceitar"))
    assert "a pessoa escolheu \"aceitar\"" in r["resposta"] and not r["pendente"]


# ------------------------------------------------------------------ sandbox Docker (opcional: FABRICA_TESTAR_DOCKER=1)
@pytest.mark.skipif(os.getenv("FABRICA_TESTAR_DOCKER") != "1", reason="defina FABRICA_TESTAR_DOCKER=1 para testar o sandbox Docker")
def test_sandbox_docker_sem_rede(tmp_path, monkeypatch):
    from fabrica_agentica.sandbox import executor

    monkeypatch.setenv("FABRICA_SANDBOX", "docker")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_rede.py").write_text(textwrap.dedent('''\
        import socket

        def test_sem_rede() -> None:
            try:
                socket.create_connection(("pypi.org", 443), timeout=3)
            except OSError:
                return
            raise AssertionError("o sandbox tem acesso à rede")
        '''), encoding="utf-8")
    r = executor.executar_testes(tmp_path)
    assert r["executou"] and r["passaram"] == 1 and r["falharam"] == 0 and r["isolamento"].startswith("docker sem rede")
