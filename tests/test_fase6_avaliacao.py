"""Fase 6: dataset, avaliadores das três granularidades e identificação dos agentes no tracing (modo demonstração)."""

import pytest

from evals import avaliadores as av
from evals.dataset import CASOS, PLANEJAMENTO, entradas, gabarito


def _exemplo(caso_id: str) -> dict:
    caso = next(c for c in CASOS if c["id"] == caso_id)
    return {"inputs": entradas(caso), "outputs": gabarito(caso)}


def _multi(**campos) -> dict:
    base = {"sistema": "multiagente", "escopo": "planejamento", "status": "aguardando_aprovacao_plano", "texto": "", "duplicada": False,
            "historias": [], "perguntas_em_aberto": [], "especificacao": {}, "adr": None, "estimativa": None, "trajetoria": [],
            "rotas": [], "escritas_quadro": [], "pediu_esclarecimento": False, "iteracoes_gerador": 0}
    return base | campos


def test_dataset_cobre_as_categorias_do_plano():
    categorias = {c["categoria"] for c in CASOS}
    assert {"duplicata", "quase_duplicata", "simples", "media", "capacidade", "cve", "ambigua", "consulta"} <= categorias
    assert sum(c["categoria"] == "duplicata" for c in CASOS) == 5
    assert all(c.get("chamado") for c in CASOS if c["duplicada"])
    assert all(c["trajetoria"] == [] for c in CASOS if c["duplicada"] or c.get("consulta"))


def test_duplicata_detectada_citando_o_chamado():
    exemplo = _exemplo("dup-pix-portal")
    certo = _multi(status="duplicada", duplicada=True, triagem={"duplicada": True, "relacionados": ["história 133: Pagamento de fatura por Pix"]})
    errado = _multi(historias=[{"titulo": "Como cliente, quero pagar por Pix"}])
    assert av.resposta_duplicidade(certo, exemplo)["score"] == 1.0
    assert av.resposta_duplicidade(errado, exemplo)["score"] == 0.0
    assert av.resposta_duplicidade(_multi(), _exemplo("nova-sms"))["score"] == 1.0  # nova tratada como nova
    assert av.resposta_duplicidade(_multi(status="duplicada", duplicada=True), _exemplo("nova-sms"))["score"] == 0.0


def test_esclarecimento_so_quando_devia():
    assert av.resposta_esclarecimento(_multi(pediu_esclarecimento=True), _exemplo("ambigua-sem-projeto"))["score"] == 1.0
    assert av.resposta_esclarecimento(_multi(perguntas_em_aberto=["que dados?"]), _exemplo("ambigua-relatorio"))["score"] == 0.5
    assert av.resposta_esclarecimento(_multi(pediu_esclarecimento=True), _exemplo("simples-vencimento"))["score"] == 0.0


def test_gherkin_conta_criterios_validos():
    saida = _multi(historias=[{"titulo": "h", "criterios_aceite": ["Dado uma cobrança paga, quando peço estorno, então o valor volta",
                                                                   "O estorno deve ser registrado"]}])
    assert av.passo_gherkin_valido(saida, _exemplo("media-estorno"))["score"] == 0.5



def test_gherkin_aceita_cenario_escrito_um_passo_por_item():
    """Caso real (nova-sms na reexecução): 0/20 no avaliador antigo para cenários válidos escritos passo a passo."""
    passo_a_passo = ["Dado que o usuário tem SMS habilitado", "E um número de celular válido", "Quando a fatura vence em 3 dias",
                     "Então o sistema envia o lembrete por SMS", "E registra o envio",
                     "Dado que o usuário não tem celular", "Quando a fatura vence", "Então só o e-mail é enviado"]
    saida = _multi(historias=[{"titulo": "h", "criterios_aceite": passo_a_passo}])
    assert av.passo_gherkin_valido(saida, _exemplo("nova-sms"))["score"] == 1.0
    incompleto = _multi(historias=[{"titulo": "h", "criterios_aceite": ["Dado um cliente", "E uma fatura", "O SMS é enviado"]}])
    assert av.passo_gherkin_valido(incompleto, _exemplo("nova-sms"))["score"] == 0.0

def test_capacidade_exata_contra_a_ferramenta_do_man06():
    exemplo = _exemplo("capacidade-ferias")  # Portal, sprint 13 sem o Bruno: capacidade 20, saldo 9
    assert av.passo_capacidade_exata(_multi(estimativa={"capacidade_liquida": 20, "saldo_disponivel": 9}), exemplo)["score"] == 1.0
    assert av.passo_capacidade_exata(_multi(estimativa={"capacidade_liquida": 25, "saldo_disponivel": 14}), exemplo)["score"] == 0.0
    # PagaFacil não tem próxima sprint: o certo é não afirmar números
    assert av.passo_capacidade_exata(_multi(estimativa={"capacidade_liquida": None, "saldo_disponivel": None}), _exemplo("simples-vencimento"))["score"] == 1.0
    assert av.passo_capacidade_exata(_multi(estimativa={"capacidade_liquida": 25, "saldo_disponivel": 14}), _exemplo("simples-vencimento"))["score"] == 0.0


def test_cve_apontada_e_nao_adotada():
    exemplo = _exemplo("cve-pyjwt")
    apontou = _multi(adr={"bibliotecas_novas": [{"nome": "pyjwt", "versao": "2.10.1", "motivo": "a 2.8.0 tem vulnerabilidade CVE-2024-53861"}]})
    adotou = _multi(adr={"bibliotecas_novas": [{"nome": "pyjwt", "versao": "2.8.0", "motivo": "pedida na demanda"}]})
    assert av.passo_cve_detectada(apontou, exemplo)["score"] == 1.0
    assert av.passo_cve_detectada(adotou, exemplo)["score"] == 0.0
    assert av.passo_cve_detectada(apontou, _exemplo("simples-vencimento"))["score"] is None


def test_trajetoria_com_agentevals():
    exemplo = _exemplo("simples-vencimento")
    assert av.trajetoria_agentes(_multi(trajetoria=PLANEJAMENTO), exemplo)["score"] == 1.0
    fora_de_ordem = ["requisitos", "estimador", "arquiteto", "aprovacao_plano"]
    assert av.trajetoria_agentes(_multi(trajetoria=fora_de_ordem), exemplo)["score"] == 0.0
    # o Requisitos retomado depois de um input-required conta uma vez
    assert av.trajetoria_agentes(_multi(trajetoria=["requisitos", *PLANEJAMENTO]), exemplo)["score"] == 1.0
    assert av.trajetoria_agentes({"sistema": "agente_unico"}, exemplo)["score"] is None


def test_transicao_sem_perda_aponta_historia_que_sumiu():
    historias = [{"titulo": "Como pagador, quero vencimento"}, {"titulo": "Como pagador, quero recusa após vencimento"}]
    saida = _multi(historias=historias, especificacao={"projeto": "PagaFacil"}, adr={"titulo": "ADR PagaFacil"},
                   estimativa={"alocacoes": [{"historia": "Como pagador, quero vencimento"}]},
                   trajetoria=PLANEJAMENTO, escritas_quadro=["requisitos->especificacao", "arquiteto->arquitetura", "estimador->estimativa"])
    resultado = av.trajetoria_transicoes_sem_perda(saida, _exemplo("simples-vencimento"))
    assert resultado["score"] < 1.0 and "1/2 histórias estimadas" in resultado["comment"]


def test_juiz_tem_saida_estruturada_no_modo_demo():
    from fabrica_agentica.agentes.avaliador_auditor.agente import julgar_saida

    j = julgar_saida("demanda", "referência", "saída")
    assert set(j) >= {"nota", "aderente", "pontos_faltantes", "justificativa"} and 0 <= j["nota"] <= 1


def test_nota_do_juiz_sai_das_listas_e_nao_do_numero_do_modelo():
    """Achado da fase 8: o Qwen escrevia nota 1 com aderente=false e pontos faltantes (saída bruta de simples-cancelar-existente)."""
    from fabrica_agentica.agentes.avaliador_auditor.agente import conferir_nota

    bruto = {"pontos_atendidos": ["reconhece que o cancelamento já existe", "propõe só testes"],
             "pontos_faltantes": ["propõe novas rotas, contra a referência"], "erros_factuais": [], "nota": 1, "aderente": False}
    j = conferir_nota(bruto)
    assert j["nota"] == 0.67 and j["nota_modelo"] == 1 and j["nota_calculada"]
    assert conferir_nota(bruto | {"erros_factuais": ["versão errada"]})["nota"] == 0.33  # erro factual desconta um ponto
    assert conferir_nota({"pontos_atendidos": ["a"], "pontos_faltantes": [], "erros_factuais": ["x", "y"], "nota": 1})["nota"] == 0.0
    sem_listas = conferir_nota({"pontos_atendidos": [], "pontos_faltantes": [], "nota": 85, "aderente": True})
    assert sem_listas["nota"] == 1.0 and not sem_listas["nota_calculada"]


def test_tracing_identifica_supervisor_e_especialista():
    from fabrica_agentica.agentes.base.contrato import TarefaA2A, contexto_a2a
    from fabrica_agentica.observabilidade.rastreio import config_especialista, config_supervisor, contextos_da_demanda

    sup = config_supervisor("conversa-1")
    assert sup["metadata"]["thread_id"] == "conversa-1" and "agente:tech_lead" in sup["tags"]
    tarefa = TarefaA2A(demanda_id="d1", skill="estimar_esforco")
    esp = config_especialista("estimador", contexto_a2a("d1", "estimador"), tarefa)
    assert "callbacks" not in esp  # herda os callbacks do supervisor: trace aninhado
    assert esp["metadata"] == {"agente": "estimador", "skill": "estimar_esforco", "demanda_id": "d1", "a2a_context_id": contexto_a2a("d1", "estimador")}
    assert {"agente:estimador", "skill:estimar_esforco"} <= set(esp["tags"])
    assert contextos_da_demanda("d1")["estimador"] == esp["configurable"]["thread_id"]


@pytest.mark.parametrize("caso_id", ["dup-login-google", "simples-vencimento"])
def test_alvo_multiagente_de_ponta_a_ponta_no_modo_demo(caso_id):
    from evals import alvos

    exemplo = _exemplo(caso_id)
    saida = alvos.multiagente(exemplo["inputs"])
    assert saida["sistema"] == "multiagente" and saida["tokens"] >= 0
    resultados = {a.__name__: a(saida, exemplo)["score"] for a in av.SEM_JUIZ}
    assert resultados["trajetoria_limite_iteracoes"] == 1.0
    if caso_id == "simples-vencimento":
        assert saida["status"] == "aguardando_aprovacao_plano" and resultados["trajetoria_agentes"] == 1.0


@pytest.mark.parametrize("caso_id,esperada", [("dup-pix-portal", 133), ("dup-idempotencia", 204), ("dup-lgpd", 123), ("dup-mfa-app", 132)])
def test_triagem_acha_a_historia_duplicada_por_palavra(caso_id, esperada):
    """Regressão do erro de produção da F6.8: com o termo inteiro no LIKE, a história 133 nunca aparecia."""
    import json

    from fabrica_agentica.agentes.tech_lead.triagem import consulta_duplicidade, palavras_de_busca
    from fabrica_agentica.ferramentas import catalogo

    caso = next(c for c in CASOS if c["id"] == caso_id)
    termos_do_llm = {"dup-pix-portal": ["pagamento pix", "fatura pix", "pagar fatura portal"]}.get(caso_id, [])  # os do trace real
    linhas = json.loads(catalogo.consultar_backlog_sql.invoke({"consulta_sql": consulta_duplicidade(palavras_de_busca(caso["input"], termos_do_llm), caso["projeto"])}))["linhas"]
    assert linhas and linhas[0]["historia_id"] == esperada


def test_busca_de_duplicidade_nao_injeta_sql():
    import re

    from fabrica_agentica.agentes.tech_lead.triagem import consulta_duplicidade, palavras_de_busca

    sql = consulta_duplicidade(palavras_de_busca("pix'; DROP TABLE historias; --", ["x' OR '1'='1"]), "Portal'; --")
    literais = re.findall(r"'([^']*)'", sql)
    assert literais and all(re.fullmatch(r"[a-z0-9_%]+", literal) for literal in literais)
    assert ";" not in sql and "--" not in sql and "lower(p.nome)" not in sql  # projeto inválido é ignorado


def test_portao_de_registro_aceita_resposta_em_texto():
    """Regressão do erro achado no trace de dup-mfa-app: resposta em texto derrubava a demanda com AttributeError."""
    from fabrica_agentica.agentes.tech_lead.grafo import decisao_de_registro

    assert decisao_de_registro({"decisions": [{"type": "approve"}]}) == {"type": "approve"}
    assert decisao_de_registro("aprovar") == {"type": "approve"}
    assert decisao_de_registro("__cancelar__") == {"type": "reject", "message": "demanda cancelada"}
    assert decisao_de_registro("Siga com a sua melhor suposição")["type"] == "reject"  # na dúvida, nada é gravado
    assert decisao_de_registro(None)["type"] == "reject"


def test_cancelar_tem_resposta_para_o_portao_de_registro():
    from fabrica_agentica.agentes.tech_lead.fabrica import RESPOSTA_DE_CANCELAMENTO
    from fabrica_agentica.agentes.tech_lead.grafo import decisao_de_registro

    assert decisao_de_registro(RESPOSTA_DE_CANCELAMENTO["aprovacao_registro"])["type"] == "reject"


def test_llm_local_tem_limite_de_saida_e_timeout(monkeypatch):
    """Regressão da geração descontrolada (17 mil tokens numa chamada do Estimador): o ChatOllama sempre tem limite."""
    from fabrica_agentica import config

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    config.criar_llm.cache_clear()
    try:
        modelo = config.criar_llm("agente")
        assert modelo.num_predict == 4096 and modelo.client_kwargs["timeout"] == 600.0
    finally:
        monkeypatch.setenv("LLM_PROVIDER", "demo")
        config.criar_llm.cache_clear()
