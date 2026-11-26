"""A página da fábrica no Streamlit (AppTest, modo demonstração): streaming, pergunta e resposta."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from tests.test_fase2_fabrica import sandbox_falso  # noqa: F401  (fixture)

PAGINA = str(Path(__file__).resolve().parent.parent / "pages" / "1_Fabrica_multiagente.py")


def _textos(at) -> str:
    return "\n".join(m.value for m in at.markdown) + "\n".join(getattr(i, "body", "") for i in at.info)


def _decidir(at, decisao: str) -> None:
    at.radio(key="decisao_humana").set_value(decisao)
    next(b for b in at.button if b.label == "Enviar decisão").click().run()
    assert not at.exception


def test_pagina_transmite_o_fluxo_e_responde_pergunta_do_especialista(sandbox_falso, banco_temporario, tmp_path, monkeypatch):
    from fabrica_agentica.a2a import transporte
    from fabrica_agentica.agentes.entrega import agente as entrega
    from fabrica_agentica.agentes.tech_lead import fabrica

    monkeypatch.setattr(entrega, "CAMINHO_LOGS", tmp_path / "logs")

    monkeypatch.setattr(transporte, "CAMINHO_CHECKPOINTS_AGENTES", tmp_path / "agentes.db")
    monkeypatch.setattr(fabrica, "CAMINHO_CHECKPOINTS_FABRICA", tmp_path / "fabrica.db")
    at = AppTest.from_file(PAGINA, default_timeout=120).run()
    assert not at.exception
    at.chat_input[0].set_value("Quero um endpoint para estornar pagamentos pagos no PagaFacil.").run()
    _decidir(at, "aprovar")  # H1: plano e alocação
    _decidir(at, "autorizar")  # H2: entrega, vendo a auditoria
    texto = _textos(at)
    assert "Agent Router" in texto and "aprovado na iteração 2" in texto and "**Entrega:**" in texto

    at.chat_input[0].set_value("Quero exportar relatórios em PDF.").run()
    assert "pergunta" in _textos(at)
    at.text_input(key="resposta_pendente").set_value("AppCampo")
    next(b for b in at.button if b.label == "Responder").click().run()
    _decidir(at, "aprovar")
    _decidir(at, "autorizar")
    assert not at.exception and "**Especificação (Requisitos):**" in _textos(at)
