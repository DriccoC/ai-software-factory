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
          "Documentação": "📝", "Consenso": "⚖️"}


def nova_fabrica(transporte: str, url: str):
    from fabrica_agentica.a2a.transporte import TransporteA2A, TransporteLocal
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica

    return Fabrica(transporte=TransporteA2A(url) if transporte == "a2a" else TransporteLocal())


with st.sidebar:
    st.title("🏭 AI Software Factory")
    st.caption("O Tech Lead supervisiona os especialistas · NovaForja (empresa fictícia)")
    transporte = st.radio("Transporte até os especialistas", ["local", "a2a"],
                          format_func={"local": "Subgrafos neste processo", "a2a": "A2A (Agent Server)"}.get)
    url = st.text_input("URL do Agent Server dos especialistas", "http://127.0.0.1:2024", disabled=transporte != "a2a")
    if st.button("Nova conversa") or "fabrica" not in st.session_state or st.session_state.get("config_fabrica") != (transporte, url):
        st.session_state.fabrica = nova_fabrica(transporte, url)
        st.session_state.config_fabrica = (transporte, url)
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

pendente = st.session_state.pendente
if pendente:
    with st.container(border=True):
        if pendente.get("tipo") == "escalonamento":
            st.warning(f"🙋 Escalonamento: {pendente.get('motivo')}")
            for b in pendente.get("bloqueantes") or []:
                st.caption(f"• {b}")
            escolha = st.radio("Decisão", pendente.get("opcoes") or ["aceitar", "mais_uma_iteracao", "encerrar"], horizontal=True)
            if st.button("Enviar decisão", type="primary"):
                st.session_state.historico.append({"papel": "user", "texto": f"Decisão: {escolha}"})
                st.session_state.pendente = None
                executar(resposta={"escolha": escolha})
                st.rerun()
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
        rotas = [{k: r.get(k) for k in ("decisao", "skill", "corrigida", "justificativa")} for r in ultimo.get("rotas") or []]
        st.dataframe(pd.DataFrame(rotas), hide_index=True, width="stretch")
    with col2, st.expander("🗂️ Quadro (Blackboard)", expanded=False):
        quadro = {k: v for k, v in ultimo["quadro"].items() if v not in (None, [], {}) and k != "historico"}
        st.code(json.dumps(quadro, ensure_ascii=False, indent=2)[:20000], language="json")
        st.caption("Escritas: " + ", ".join(f"{h['autor']}→{h['secao']}" for h in ultimo["quadro"].get("historico", [])))
