"""Alvos da avaliação (F6.5 e F6.6): a mesma demanda no sistema multiagente e no agente único da etapa 1.

Os dois devolvem uma saída NORMALIZADA (mesmas chaves), para que os mesmos avaliadores comparem os dois sistemas.
O que um sistema não produz fica vazio, e o avaliador correspondente devolve "não se aplica" (score None).

Escopo do multiagente:
- "planejamento": da triagem até o ponto H1 (aprovação do plano). É o trecho comparável com o agente único, que
  planeja mas não escreve código. A execução para no H1, sem aprovar: nada é registrado nem publicado.
- "completo": segue até o fim com decisões automáticas registradas como tal (H1 aprova; H2 autoriza só se a auditoria
  for fiel, senão rejeita com o motivo; escalonamento e orçamento encerram). O PR fica no modo simulado.

Isolamento: cada execução usa uma cópia do backlog e um Store de longo prazo vazio, numa pasta temporária. Sem isso,
uma demanda avaliada viraria "demanda anterior" na memória e contaminaria a triagem do caso seguinte.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

RESPOSTA_PADRAO = "Siga com a sua melhor suposição, registre a premissa no artefato e continue."
MAX_PAUSAS = 12


@contextmanager
def ambiente_isolado(prefixo: str = "aval") -> Iterator[str]:
    from fabrica_agentica import config
    from fabrica_agentica.agentes.entrega import agente as entrega
    from fabrica_agentica.ferramentas import acoes, apis, sql

    pasta = tempfile.mkdtemp(prefix=f"{prefixo}-")
    copia = os.path.join(pasta, "backlog.db")
    shutil.copy(config.CAMINHO_BANCO, copia)
    antigos = (config.CAMINHO_BANCO, acoes.CAMINHO_BANCO, acoes.CAMINHO_MEMORIA, apis.CAMINHO_LOGS, entrega.CAMINHO_LOGS, sql.conexao_leitura,
               os.environ.get("FABRICA_STORE"))
    original = sql.conexao_leitura
    config.CAMINHO_BANCO = acoes.CAMINHO_BANCO = Path(copia)
    acoes.CAMINHO_MEMORIA = Path(pasta) / "memoria.db"
    apis.CAMINHO_LOGS = entrega.CAMINHO_LOGS = Path(pasta)
    sql.conexao_leitura = lambda caminho=Path(copia): original(caminho)
    os.environ["FABRICA_STORE"] = os.path.join(pasta, "store.db")
    try:
        yield pasta
    finally:
        config.CAMINHO_BANCO, acoes.CAMINHO_BANCO, acoes.CAMINHO_MEMORIA, apis.CAMINHO_LOGS, entrega.CAMINHO_LOGS, sql.conexao_leitura, store = antigos
        if store is None:
            os.environ.pop("FABRICA_STORE", None)
        else:
            os.environ["FABRICA_STORE"] = store
        shutil.rmtree(pasta, ignore_errors=True)


def _tokens(uso: dict) -> int:
    return int(sum((u or {}).get("total_tokens", 0) for u in (uso or {}).values()))


# ------------------------------------------------------------------------------------------- multiagente
def resposta_automatica(pendente: dict, inputs: dict) -> Any:
    tipo = pendente.get("tipo")
    if tipo == "aprovacao_plano":
        return {"decisao": "aprovar", "responsavel": "avaliação automática (F6.5)", "observacoes": "aprovação automática da avaliação"}
    if tipo == "autorizacao_entrega":
        if (pendente.get("auditoria") or {}).get("fiel"):
            return {"decisao": "autorizar", "responsavel": "avaliação automática (F6.5)", "motivo": "auditoria fiel"}
        return {"decisao": "rejeitar", "responsavel": "avaliação automática (F6.5)", "motivo": "auditoria não fiel"}
    if tipo in ("escalonamento", "falha_de_agente"):  # a avaliação mede o que o watchdog recupera sozinho
        return {"escolha": "encerrar"}
    if tipo == "orcamento":
        return {"decisao": "encerrar", "responsavel": "avaliação automática (F6.5)"}
    if tipo == "aprovacao_registro":  # caminho de consulta (grafo da etapa 1): a avaliação nunca grava no backlog
        return {"decisions": [{"type": "reject", "message": "avaliação automática: nada é registrado"}]}
    return inputs.get("esclarecimento") or RESPOSTA_PADRAO  # pergunta de especialista (input-required)


def multiagente(inputs: dict, escopo: str = "planejamento") -> dict:
    from langchain_core.callbacks import get_usage_metadata_callback
    from langgraph.checkpoint.memory import InMemorySaver

    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    with ambiente_isolado("multi"):
        fabrica = Fabrica(transporte=TransporteLocal(checkpointer=InMemorySaver()), checkpointer=InMemorySaver())
        thread = f"aval-{inputs.get('caso_id', 'caso')}-{uuid.uuid4().hex[:6]}"
        pausas: list[dict] = []
        inicio = time.perf_counter()
        with get_usage_metadata_callback() as uso:
            resultado = fabrica.enviar(inputs["input"], thread)
            for _ in range(MAX_PAUSAS):
                pendente = resultado.get("pendente")
                if not pendente:
                    break
                tipo = pendente.get("tipo") or "pergunta_de_especialista"
                if escopo == "planejamento" and tipo in ("aprovacao_plano", "aprovacao_registro"):
                    pausas.append({"tipo": tipo, "resposta": None})
                    break
                resposta = resposta_automatica(pendente, inputs)
                pausas.append({"tipo": tipo, "pergunta": pendente.get("pergunta"), "agente": pendente.get("agente"), "resposta": resposta})
                resultado = fabrica.responder(thread, resposta)
            uso_tokens = dict(uso.usage_metadata)
        duracao = round(time.perf_counter() - inicio, 1)
        estado = dict(fabrica.estado(thread))
    return normalizar_multiagente(resultado, estado, pausas, uso_tokens, duracao, escopo)


def normalizar_multiagente(resultado: dict, estado: dict, pausas: list[dict], uso: dict, duracao: float, escopo: str) -> dict:
    quadro = resultado.get("quadro") or estado.get("quadro") or {}
    if hasattr(quadro, "model_dump"):
        quadro = quadro.model_dump(mode="json")
    rotas = resultado.get("rotas") or []
    saida = resultado.get("saida") or {}
    triagem = quadro.get("triagem") or {}
    especificacao = quadro.get("especificacao") or {}
    pendente = resultado.get("pendente") or {}
    if saida.get("status"):
        status = saida["status"]
    elif pendente.get("tipo") == "aprovacao_plano":
        status = "aguardando_aprovacao_plano"
    elif pendente.get("tipo") == "aprovacao_registro":
        status = "aguardando_aprovacao_registro"  # o pedido foi atendido como consulta e o Tech Lead propôs registrar
    elif not quadro.get("demanda"):
        status = "consulta"
    else:
        status = "interrompida"
    trajetoria = [r.get("decisao") for r in rotas if r.get("decisao") not in (None, "concluir")]
    return {
        "sistema": "multiagente", "escopo": escopo, "status": status,
        "texto": resultado.get("resposta") or "",
        "duplicada": triagem.get("duplicada"), "triagem": triagem,
        "historias": ((especificacao.get("plano") or {}).get("historias")) or [],
        "perguntas_em_aberto": especificacao.get("perguntas_em_aberto") or [],
        "especificacao": especificacao, "adr": quadro.get("arquitetura"), "estimativa": quadro.get("estimativa"),
        "pareceres": quadro.get("pareceres") or {}, "consenso": quadro.get("consenso"), "codigo": quadro.get("codigo"),
        "auditoria": quadro.get("auditoria"), "entrega": quadro.get("entrega"),
        "trajetoria": trajetoria,
        "rotas": [{k: r.get(k) for k in ("decisao", "skill", "sugerido", "corrigida", "controle", "elegiveis", "aguardando")} for r in rotas],
        "entrada": resultado.get("entrada") or estado.get("entrada"),  # decisão do Agent Router da entrada (F7.2)
        "escritas_quadro": [f"{h.get('autor')}->{h.get('secao')}" for h in quadro.get("historico") or []],
        "custos": quadro.get("custos") or [],
        "revisoes": [r for r in estado.get("revisoes") or [] if r.get("demanda_id") == estado.get("demanda_id")],
        "pausas": pausas, "intervencoes_humanas": len(pausas),
        "pediu_esclarecimento": any(p["tipo"] == "pergunta_de_especialista" for p in pausas),
        "iteracoes_gerador": trajetoria.count("gerador"),
        "falhas": saida.get("falhas") or [r for r in quadro.get("custos") or [] if r.get("erro")],
        "tokens": _tokens(uso), "duracao_s": duracao,
    }


# ------------------------------------------------------------------------------------------- agente único
def agente_unico(inputs: dict) -> dict:
    from langchain_core.callbacks import get_usage_metadata_callback

    from fabrica_agentica.agentes.integrador import TechLeadAgentico

    with ambiente_isolado("unico"):
        agente = TechLeadAgentico(usuario=f"aval-{uuid.uuid4().hex[:6]}", motor="grafo", gravar_memorias=False)
        pausas: list[dict] = []
        inicio = time.perf_counter()
        with get_usage_metadata_callback() as uso:
            turno = agente.conversar(inputs["input"])
            turnos = [turno]
            if turno.pediu_esclarecimento:
                resposta = inputs.get("esclarecimento") or RESPOSTA_PADRAO
                pausas.append({"tipo": "pergunta_ao_usuario", "pergunta": turno.resposta, "resposta": resposta})
                turno = agente.conversar(resposta)
                turnos.append(turno)
            if turno.pendencias:
                pausas.append({"tipo": "aprovacao_registro", "resposta": None})  # o registro espera a aprovação humana
            uso_tokens = dict(uso.usage_metadata)
        duracao = round(time.perf_counter() - inicio, 1)
    return normalizar_agente_unico(turnos, pausas, uso_tokens, duracao)


def _plano_da_trajetoria(turno) -> dict:
    for passo in reversed(turno.trajetoria):
        if passo.get("ferramenta") in ("decompor_demanda", "propor_registro_backlog"):
            try:
                dado = json.loads(passo.get("observacao") or "{}")
            except (TypeError, ValueError):
                continue
            plano = dado.get("plano", dado) if isinstance(dado, dict) else {}
            if isinstance(plano, dict) and plano.get("historias"):
                return plano
    for pendencia in turno.pendencias:
        plano = (pendencia or {}).get("plano") or {}
        if plano.get("historias"):
            return plano
    return {}


def _capacidade_da_trajetoria(turno) -> dict:
    for passo in reversed(turno.trajetoria):
        if passo.get("ferramenta") == "calcular_capacidade_sprint":
            try:
                return json.loads(passo.get("observacao") or "{}")
            except (TypeError, ValueError):
                return {}
    return {}


def normalizar_agente_unico(turnos: list, pausas: list[dict], uso: dict, duracao: float) -> dict:
    final = turnos[-1]
    plano = _plano_da_trajetoria(final)
    return {
        "sistema": "agente_unico", "escopo": "planejamento",
        "status": "aguardando_aprovacao_registro" if final.pendencias else "respondida",
        "texto": final.resposta or "",
        "duplicada": None, "triagem": {},
        "historias": plano.get("historias") or [], "perguntas_em_aberto": [],
        "especificacao": {"plano": plano} if plano else {}, "adr": None,
        "estimativa": None, "capacidade_consultada": _capacidade_da_trajetoria(final),
        "pareceres": {}, "consenso": None, "codigo": None, "auditoria": None, "entrega": None,
        "trajetoria": [], "ferramentas": [f for t in turnos for f in t.ferramentas],
        "rotas": [], "escritas_quadro": [], "custos": [],
        "pausas": pausas, "intervencoes_humanas": len(pausas),
        "pediu_esclarecimento": any(t.pediu_esclarecimento for t in turnos),
        "iteracoes_gerador": 0, "falhas": [],
        "verificacao_aprovada": bool(final.verificacao.aprovado) if final.verificacao else None,
        "tokens": _tokens(uso), "duracao_s": duracao,
    }
