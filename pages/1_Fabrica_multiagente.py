"""Página da fábrica multiagente: o Tech Lead como supervisor, com o fluxo transmitido em tempo real.

Executar:  streamlit run app.py   (a página aparece no menu lateral)
- Cada passo do supervisor (triagem, decisões do Agent Router, delegações) e dos especialistas (ferramentas
  chamadas, artefato pronto) aparece enquanto acontece (stream "updates" + "custom" do LangGraph; no
  transporte A2A, os eventos vêm do message/stream).
- Perguntas de especialistas e escalonamentos pausam o fluxo (interrupt) e são respondidos aqui (resume).
"""

from __future__ import annotations

import json
import uuid

import pandas as pd
import streamlit as st

from fabrica_agentica.config import provedor

st.set_page_config(page_title="AI Software Factory", page_icon="🏭", layout="wide")

ICONES = {"Tech Lead": "🧑‍💼", "Triagem": "🔎", "Agent Router": "🧭", "Pessoa": "🙋", "Requisitos": "📋", "Arquiteto": "📐",
          "Estimador": "📊", "Gerador de Código": "⌨️", "Revisor de Código": "🔍", "QA / Testes": "🧪", "Segurança": "🛡️",
          "Documentação": "📝", "Consenso": "⚖️", "Avaliador / Auditor": "🧾", "Entrega": "🚚", "Líder de Planejamento": "🗂️",
          "Líder de Engenharia": "🛠️", "Watchdog": "⏱️"}


def nova_fabrica(transporte: str, url: str, hierarquica: bool = False):
    from fabrica_agentica.a2a.transporte import TransporteA2A, TransporteLocal
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    return Fabrica(transporte=TransporteA2A(url) if transporte == "a2a" else TransporteLocal(), hierarquico=hierarquica)


with st.sidebar:
    st.title("🏭 AI Software Factory")
    st.caption("O Tech Lead supervisiona os especialistas · NovaForja (empresa fictícia)")
    transporte = st.radio("Transporte até os especialistas", ["local", "a2a"],
                          format_func={"local": "Subgrafos neste processo", "a2a": "A2A (Agent Server)"}.get)
    url = st.text_input("URL do Agent Server dos especialistas", "http://127.0.0.1:2024", disabled=transporte != "a2a")
    arquitetura = st.radio("Arquitetura", ["v1", "v2"], format_func={
        "v1": "Versão 1: Tech Lead supervisiona os 10 especialistas", "v2": "Versão 2: hierárquica, com líderes de célula (AgentTool)"}.get)
    config = (transporte, url, arquitetura)
    if st.button("Nova conversa") or "fabrica" not in st.session_state or st.session_state.get("config_fabrica") != config:
        st.session_state.fabrica = nova_fabrica(transporte, url, hierarquica=arquitetura == "v2")
        st.session_state.config_fabrica = config
        st.session_state.thread = f"ui-{uuid.uuid4().hex[:8]}"
        st.session_state.historico = []
        st.session_state.pendente = None
        st.session_state.ultimo = None
    st.caption(f"Conversa: {st.session_state.thread} · provedor: {provedor()}")

st.header("Fábrica multiagente")


def mostrar_evento(tipo: str, ev: dict) -> str:
    if tipo == "supervisor":
        linha = f"{ICONES.get(ev['titulo'], '•')} **{ev['titulo']}** {ev['detalhe']}"
        if ev.get("justificativa"):
            linha += f"  \n<small>{ev['justificativa'][:240]}</small>"
        return linha
    return f"&nbsp;&nbsp;&nbsp;&nbsp;↳ `{ev.get('agente')}` {ev.get('detalhe')}"


def executar(**kwargs) -> None:
    linhas: list[str] = []
    with st.status("A fábrica está trabalhando...", expanded=True) as status:
        for tipo, ev in st.session_state.fabrica.transmitir(st.session_state.thread, **kwargs):
            if tipo == "fim":
                st.session_state.ultimo = ev
                st.session_state.pendente = ev.get("pendente")
                break
            linha = mostrar_evento(tipo, ev)
            linhas.append(linha)
            st.markdown(linha, unsafe_allow_html=True)
        status.update(label="Aguardando você" if st.session_state.pendente else "Concluído", state="complete", expanded=False)
    resultado = st.session_state.ultimo or {}
    st.session_state.historico.append({"papel": "assistant", "eventos": linhas, "texto": resultado.get("resposta", "")})


for item in st.session_state.historico:
    with st.chat_message("user" if item["papel"] == "user" else "assistant"):
        if item.get("eventos"):
            with st.expander(f"Passos ({len(item['eventos'])})"):
                for linha in item["eventos"]:
                    st.markdown(linha, unsafe_allow_html=True)
        if item.get("texto"):
            st.markdown(item["texto"])

def enviar_decisao(resposta) -> None:
    st.session_state.historico.append({"papel": "user", "texto": f"Decisão: {resposta.get('decisao') or resposta.get('escolha')}"})
    st.session_state.pendente = None
    executar(resposta=resposta)
    st.rerun()


pendente = st.session_state.pendente
if pendente:
    with st.container(border=True):
        if pendente.get("tipo") == "aprovacao_plano":
            st.warning(f"🙋 H1 · Aprovação do plano ({pendente.get('modalidade')}): épico **{pendente.get('epico')}** · projeto {pendente.get('projeto')}")
            st.dataframe(pd.DataFrame(pendente.get("historias") or []), hide_index=True, width="stretch")
            st.caption(f"Arquitetura: {pendente.get('arquitetura')} · Estimativa: {pendente.get('estimativa')}")
            if pendente.get("alocacoes"):
                st.dataframe(pd.DataFrame(pendente["alocacoes"]), hide_index=True, width="stretch")
            decisao = st.radio("Decisão", pendente.get("opcoes") or ["aprovar", "editar", "rejeitar"], horizontal=True, key="decisao_humana")
            observacoes = st.text_area("Observações ou edições (prevalecem sobre a especificação)", key="observacoes_humanas")
            if st.button("Enviar decisão", type="primary"):
                enviar_decisao({"decisao": decisao, "responsavel": "pessoa usuária (interface)", "observacoes": observacoes,
                                "edicoes": observacoes if decisao == "editar" else None})
        elif pendente.get("tipo") == "autorizacao_entrega":
            auditoria = pendente.get("auditoria") or {}
            st.warning(f"🙋 H2 · Autorização da entrega ({pendente.get('modalidade')}): " + "; ".join(pendente.get("acoes") or []))
            st.markdown(f"Auditoria de fidelidade: **{'fiel' if auditoria.get('fiel') else 'NÃO fiel'}** · "
                        f"{auditoria.get('cumpridas')}/{auditoria.get('total')} instruções cumpridas · consenso {pendente.get('consenso')}")
            for item in (auditoria.get("descumpridas") or []) + (auditoria.get("sem_evidencia") or []):
                st.caption(f"• [{'descumprida' if item.get('cumprida') is False else 'sem evidência'}] {item.get('instrucao')}: {item.get('evidencia')}")
            st.caption(f"PR: {pendente.get('pr')}")
            decisao = st.radio("Decisão", pendente.get("opcoes") or ["autorizar", "rejeitar"], horizontal=True, key="decisao_humana")
            rotulo = ("Justificativa (obrigatória: a auditoria não é fiel, e autorizar sem justificar vale como rejeição)"
                      if pendente.get("exige_justificativa_para_autorizar") else "Motivo (obrigatório para rejeitar)")
            motivo = st.text_input(rotulo, key="motivo_humano")
            if st.button("Enviar decisão", type="primary"):
                enviar_decisao({"decisao": decisao, "responsavel": "pessoa usuária (interface)", "motivo": motivo})
        elif pendente.get("tipo") == "orcamento":
            gasto, limites = pendente.get("gasto") or {}, pendente.get("limites") or {}
            st.warning(f"🙋 Orçamento da demanda estourado ({pendente.get('motivo')})")
            st.caption(f"Gasto: {gasto.get('tokens')} tokens{' (estimados)' if gasto.get('tokens_estimados') else ''}, {gasto.get('tempo_s')} s · "
                       f"orçamento: {limites.get('tokens')} tokens, {limites.get('tempo_s')} s")
            st.dataframe(pd.DataFrame([{"agente": a, **v} for a, v in (pendente.get("por_agente") or {}).items()]), hide_index=True, width="stretch")
            decisao = st.radio("Decisão", pendente.get("opcoes") or ["ampliar", "encerrar"], horizontal=True, key="decisao_humana")
            if st.button("Enviar decisão", type="primary"):
                enviar_decisao({"decisao": decisao, "responsavel": "pessoa usuária (interface)"})
        elif pendente.get("tipo") == "aprovacao_registro":
            pedidos = pendente.get("action_requests") or []
            st.warning("🙋 Registro no backlog: " + "; ".join(p.get("description", p.get("name", "")) for p in pedidos))
            for pedido in pedidos:
                st.code(json.dumps(pedido.get("args"), ensure_ascii=False, indent=2)[:4000], language="json")
            escolha = st.radio("Decisão", ["approve", "reject"], horizontal=True, key="decisao_humana",
                               format_func={"approve": "aprovar", "reject": "rejeitar"}.get)
            motivo = st.text_input("Motivo (para rejeitar)", key="motivo_humano")
            if st.button("Enviar decisão", type="primary"):
                enviar_decisao({"decisions": [{"type": escolha, "message": motivo}], "decisao": escolha})
        elif pendente.get("tipo") == "falha_de_agente":
            st.error(f"🙋 {pendente.get('agente')} falhou mesmo com as novas tentativas do watchdog: {pendente.get('erro')}")
            st.dataframe(pd.DataFrame(pendente.get("tentativas") or []), hide_index=True, width="stretch")
            escolha = st.radio("Decisão", pendente.get("opcoes") or ["tentar_de_novo", "encerrar"], horizontal=True, key="decisao_humana")
            if st.button("Enviar decisão", type="primary"):
                enviar_decisao({"escolha": escolha})
        elif pendente.get("tipo") == "escalonamento":
            st.warning(f"🙋 Escalonamento: {pendente.get('motivo')}")
            for b in pendente.get("bloqueantes") or []:
                st.caption(f"• {b}")
            escolha = st.radio("Decisão", pendente.get("opcoes") or ["aceitar", "mais_uma_iteracao", "encerrar"], horizontal=True, key="decisao_humana")
            if st.button("Enviar decisão", type="primary"):
                enviar_decisao({"escolha": escolha})
        else:
            st.info(f"🙋 {pendente.get('agente', 'Especialista')} pergunta: {pendente.get('pergunta')}")
            resposta = st.text_input("Sua resposta", key="resposta_pendente")
            if st.button("Responder", type="primary") and resposta:
                st.session_state.historico.append({"papel": "user", "texto": resposta})
                st.session_state.pendente = None
                executar(resposta=resposta)
                st.rerun()

pedido = st.chat_input("Descreva uma demanda (ex.: quero um endpoint de estorno no PagaFacil) ou faça uma consulta",
                       disabled=bool(pendente))
if pedido:
    st.session_state.historico.append({"papel": "user", "texto": pedido})
    with st.chat_message("user"):
        st.markdown(pedido)
    with st.chat_message("assistant"):
        executar(mensagem=pedido)
    st.rerun()

ultimo = st.session_state.ultimo or {}
if ultimo.get("quadro"):
    col1, col2 = st.columns(2)
    with col1, st.expander("🧭 Rotas do Agent Router", expanded=False):
        rotas = [{k: (", ".join(r[k]) if isinstance(r.get(k), list) else r.get(k)) for k in ("decisao", "skill", "elegiveis", "justificativa")}
                 for r in ultimo.get("rotas") or []]
        st.dataframe(pd.DataFrame(rotas), hide_index=True, width="stretch")
    with col2, st.expander("🗂️ Quadro (Blackboard)", expanded=False):
        quadro = {k: v for k, v in ultimo["quadro"].items() if v not in (None, [], {}) and k != "historico"}
        st.code(json.dumps(quadro, ensure_ascii=False, indent=2)[:20000], language="json")
        st.caption("Escritas: " + ", ".join(f"{h['autor']}→{h['secao']}" for h in ultimo["quadro"].get("historico", [])))
