"""Interface Streamlit do Tech Lead Agêntico.

Executar:  streamlit run app.py
Mostra, para cada resposta: a trajetória de ferramentas (com o tipo de cada uma), o
relatório de verificação (afirmações, NLI, coerência) e as memórias de longo prazo usadas.
Registros no backlog e issues no GitHub só acontecem depois do clique em "Aprovar".
"""

from __future__ import annotations

import base64
import json
import threading
import traceback
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx

from fabrica_agentica.config import descrever_ambiente, modo_demo, provedor

st.set_page_config(page_title="Tech Lead Agêntico", page_icon="🛠️", layout="wide")


@st.cache_resource(show_spinner="Carregando modelos locais (embeddings, NLI e índice FAISS)...")
def aquecer_modelos() -> bool:
    from fabrica_agentica.ferramentas import rag
    from fabrica_agentica.verificacao.verificador import _modelo_nli

    rag.carregar_indice()
    _modelo_nli()
    return True


def novo_agente(usuario: str, motor: str, verificar: bool):
    from fabrica_agentica.agentes.integrador import TechLeadAgentico

    return TechLeadAgentico(usuario=usuario, motor=motor, verificar_respostas=verificar)


# Enquanto o agente processa uma pergunta, a interface fica bloqueada: no Streamlit, qualquer envio ou
# clique reinicia o script e abortaria o turno no meio (a pergunta ficaria sem resposta).
processando = bool(st.session_state.get("pergunta_pendente"))

# ------------------------------------------------------------------ barra lateral
with st.sidebar:
    st.title("🛠️ Tech Lead Agêntico")
    st.caption("1º agente da fábrica agêntica de software · NovaForja (empresa fictícia)")
    if modo_demo():
        st.warning("Modo demonstração: modelo roteirizado, sem chave de API e sem custo.")
    usuario = st.text_input("Usuário (escopo da memória de longo prazo)", value="adriano", disabled=processando)
    motor = st.radio("Motor do agente", ["grafo", "executor", "langgraph"], format_func={
        "grafo": "StateGraph explícito (etapa 2)", "executor": "AgentExecutor + RunnableWithMessageHistory",
        "langgraph": "LangGraph (create_agent + HITL)"}.get,
        disabled=processando)
    verificar = st.toggle("Verificar respostas (NLI + coerência)", value=True, disabled=processando)
    configuracao = (usuario, motor, verificar)
    # "Nova sessão" continua ativo durante o processamento: é a saída de emergência para recomeçar.
    if st.button("🆕 Nova sessão", use_container_width=True) or st.session_state.get("configuracao") != configuracao:
        st.session_state.configuracao = configuracao
        st.session_state.agente = novo_agente(*configuracao)
        st.session_state.mensagens = []
        st.session_state.decisoes = {}
        st.session_state.pergunta_pendente = None
        processando = False
    if st.button("💾 Encerrar sessão (gravar episódio)", use_container_width=True, disabled=processando):
        episodio = st.session_state.agente.encerrar_sessao()
        st.success(f"Episódio gravado: {episodio['conteudo'] if episodio else 'sessão vazia'}")
    with st.expander("⚙️ Ambiente"):
        st.code(descrever_ambiente())
        st.caption(f"Sessão: {st.session_state.agente.sessao_id}")
    with st.expander("🧠 Memória de longo prazo"):
        for m in st.session_state.agente.memoria_longa.listar():
            st.markdown(f"- `{m['tipo']}` {m['conteudo']}")
    logo = Path(__file__).parent / "assets" / "infnet_logo.png"
    logo_html = (
        f"<img src='data:image/png;base64,{base64.b64encode(logo.read_bytes()).decode()}' width='56' "
        "style='margin:8px 0 4px; background:white; border-radius:50%; padding:2px'><br>"
        if logo.exists() else "<br>"
    )
    st.markdown(
        "<br>" * 3
        + "<div style='font-size:0.85em; opacity:0.75; text-align:center'>"
        f"MBA - Engenharia de IA<br>{logo_html}Instituto Infnet<br><br>©2026 Adriano de Carvalho</div>",
        unsafe_allow_html=True,
    )

aquecer_modelos()
agente = st.session_state.agente


# ------------------------------------------------------------------ painéis de cada resposta
def painel_turno(turno: dict, indice: int) -> None:
    v = turno.get("verificacao")
    if v:
        selo = "✅ Verificação: APROVADA" if v["aprovado"] else "⚠️ Verificação: REPROVADA"
        if turno.get("corrigida"):
            selo += " (resposta corrigida automaticamente)"
        st.caption(selo)
    colunas = st.columns(3)
    with colunas[0].expander(f"🔧 Trajetória ({len(turno['trajetoria'])} ferramentas)"):
        if turno["trajetoria"]:
            st.dataframe(pd.DataFrame([{"tipo": p["tipo"], "ferramenta": p["ferramenta"], "argumentos": json.dumps(p["argumentos"], ensure_ascii=False)[:120]}
                                       for p in turno["trajetoria"]]), hide_index=True, use_container_width=True)
        else:
            st.write("Nenhuma ferramenta usada neste turno.")
    with colunas[1].expander("🛡️ Verificação"):
        if v:
            st.dataframe(pd.DataFrame([{"tipo": a["tipo"], "NLI": a["nli"], "contradição": a["prob_contradicao"], "afirmação": a["texto"]}
                                       for a in v["afirmacoes"]]), hide_index=True, use_container_width=True)
            st.markdown(f"**Coerência lógica:** {v['coerencia']['veredito']} · falhas: {', '.join(v['coerencia']['falhas'])}")
            if v["motivos"]:
                st.markdown("**Motivos da reprovação:** " + " | ".join(v["motivos"]))
            st.caption(v["coerencia"]["justificativa"])
            if turno.get("corrigida") and turno.get("verificacao_rascunho"):
                st.markdown("**Rascunho reprovado:**")
                st.caption(turno["resposta_rascunho"][:1500])
                st.markdown("**Motivos:** " + " | ".join(turno["verificacao_rascunho"]["motivos"]))
        else:
            st.write("Sem ferramentas neste turno: nada a verificar.")
    with colunas[2].expander(f"🧠 Memórias usadas ({len(turno['memorias_usadas'])})"):
        for m in turno["memorias_usadas"] or ["(nenhuma)"]:
            st.markdown(f"- {m}")

    for j, pendencia in enumerate(turno.get("pendencias", [])):
        chave = f"{indice}-{j}"
        with st.container(border=True):
            st.markdown("**📝 Aprovação humana necessária**")
            if pendencia.get("tipo") == "langgraph_hitl":
                st.json(pendencia["requisicao"], expanded=False)
            else:
                st.markdown(f"Projeto **{pendencia['projeto']}** · sprint {pendencia['sprint']} · {pendencia['total_pontos']} pontos · "
                            f"abrir issues: {'sim' if pendencia['abrir_issues'] else 'não'}")
                for h in pendencia["historias"]:
                    st.markdown(f"- {h}")
            decisao = st.session_state.decisoes.get(chave)
            if decisao:
                if decisao.startswith("Aprovado"):
                    st.success(decisao)
                else:
                    st.info(decisao)
            else:
                c1, c2 = st.columns(2)
                if c1.button("✅ Aprovar e gravar", key=f"ok-{chave}", disabled=processando):
                    with st.spinner("Gravando no backlog e abrindo issues..."):
                        r = agente.aprovar(pendencia, aprovado_por=usuario)
                    issues = r.get("issues") if isinstance(r, dict) else None
                    texto = f"Aprovado: {len(r.get('historias_criadas', []))} histórias gravadas" if "historias_criadas" in r else f"Aprovado. {r.get('resposta', '')[:400]}"
                    if issues:
                        texto += " · issues: " + ", ".join(f"[#{i['numero']}]({i['url']})" if str(i.get("url", "")).startswith("http") else f"#{i['numero']} ({i.get('modo')})" for i in issues)
                    st.session_state.decisoes[chave] = texto
                    st.rerun()
                if c2.button("❌ Rejeitar", key=f"no-{chave}", disabled=processando):
                    agente.rejeitar(pendencia, "Rejeitado na interface.")
                    st.session_state.decisoes[chave] = "Rejeitado: nada foi gravado."
                    st.rerun()


# ------------------------------------------------------------------ chat
st.header("Planeje demandas, consulte o backlog, normas e bibliotecas")
st.caption(f"Provedor: **{provedor()}** · motor: **{motor}** · verificação: **{'ligada' if verificar else 'desligada'}**")

def painel_etapas(turno: dict) -> None:
    """Etapas executadas no turno, recolhidas (o painel ao vivo some no rerun; este fica no histórico)."""
    etapas = turno.get("etapas") or []
    if etapas:
        with st.status(f"Concluído em {turno.get('duracao_s')}s · {len(etapas)} etapas", state="complete", expanded=False):
            for texto in etapas:
                st.markdown(f":gray[{texto}] ✓")


for i, (papel, texto, turno) in enumerate(st.session_state.mensagens):
    with st.chat_message(papel):
        if turno:
            painel_etapas(turno)
        st.markdown(texto)
        if turno:
            painel_turno(turno, i)

def aprovacao_langgraph_pendente() -> bool:
    """No LangGraph o grafo fica PAUSADO até a decisão: uma nova mensagem não seria processada."""
    for i, (_, _, turno) in enumerate(st.session_state.mensagens):
        for j, pendencia in enumerate((turno or {}).get("pendencias", [])):
            if pendencia.get("tipo") == "langgraph_hitl" and f"{i}-{j}" not in st.session_state.decisoes:
                return True
    return False


bloqueada = True
if processando:
    aviso_entrada = "⏳ Aguarde: o agente está trabalhando na sua demanda..."
elif aprovacao_langgraph_pendente():
    aviso_entrada = "📝 Aprove ou rejeite o registro pendente acima para continuar a conversa."
else:
    aviso_entrada = "Ex.: Quero login com Google (Google Identity Services) no projeto Portal na próxima sprint."
    bloqueada = False

# O envio só registra a pergunta e reinicia a página; o processamento acontece no ciclo seguinte,
# já com a caixa de texto e os botões desativados.
if pergunta := st.chat_input(aviso_entrada, disabled=bloqueada):
    st.session_state.mensagens.append(("user", pergunta, None))
    st.session_state.pergunta_pendente = pergunta
    st.rerun()

if processando:
    pergunta = st.session_state.pergunta_pendente
    desfecho = None  # "ok" | "erro" | None (turno interrompido)
    with st.chat_message("assistant"):
        from fabrica_agentica.observabilidade.progresso import ETAPAS, ProgressoCallback

        # Painel de progresso: cada etapa e cada ferramenta aparece em linguagem natural, ao vivo.
        painel = st.status("Trabalhando na sua demanda...", expanded=True)
        linhas: list = []  # (espaço reservado na tela, texto da etapa)
        encerrado = threading.Event()  # depois do fim do turno, nenhuma thread escreve mais na página
        trava = threading.Lock()  # ferramentas paralelas (LangGraph) não escrevem ao mesmo tempo

        def concluir_ultima() -> None:
            if linhas:
                espaco, texto = linhas[-1]
                espaco.markdown(f":gray[{texto}] ✓")

        contexto_pagina = get_script_run_ctx()

        def avisar(texto: str) -> None:
            if encerrado.is_set():
                return
            # O LangGraph executa as ferramentas numa thread de trabalho; sem o contexto da página,
            # o Streamlit descarta em silêncio o que essa thread escreve.
            if get_script_run_ctx() is None and contexto_pagina is not None:
                add_script_run_ctx(threading.current_thread(), contexto_pagina)
            with trava:
                concluir_ultima()
                espaco = painel.empty()
                espaco.markdown(f"**{texto}…**")
                linhas.append((espaco, texto))
                painel.update(label=f"{texto}…", expanded=True)  # sem expanded, o update recolhe o painel

        agente.ao_progresso = lambda etapa: avisar(ETAPAS.get(etapa, etapa))
        agente.callbacks = [ProgressoCallback(avisar)]
        try:
            turno = agente.conversar(pergunta)
            desfecho = "ok"
        except Exception as erro:  # falha do modelo, da rede ou de uma ferramenta: registra e libera a tela
            traceback.print_exc()
            desfecho = "erro"
            st.session_state.mensagens.append(("assistant", f"⚠️ Não consegui processar a demanda ({type(erro).__name__}: "
                                               f"{str(erro)[:300]}). Envie a mensagem de novo.", None))
        finally:
            encerrado.set()
            st.session_state.pergunta_pendente = None
            if desfecho is None:  # interrompido (botão Stop ou Nova sessão): a pergunta não fica órfã
                st.session_state.mensagens.append(("assistant", "⚠️ Processamento interrompido antes da resposta. "
                                                   "Envie a mensagem de novo.", None))
        if desfecho == "ok":
            concluir_ultima()
            from fabrica_agentica.agentes.integrador import turno_como_dict

            dados = turno_como_dict(turno)
            dados["etapas"] = [texto for _, texto in linhas]
            st.session_state.mensagens.append(("assistant", turno.resposta, dados))
    st.rerun()
