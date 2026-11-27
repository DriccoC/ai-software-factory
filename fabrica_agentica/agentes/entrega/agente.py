"""Agente Entrega: publica a branch, abre o pull request e registra as histórias no backlog.

É um agente DETERMINÍSTICO de propósito: ações com efeito colateral (push, PR, gravação no backlog, issues) não
devem depender de uma decisão do modelo, e sim de uma autorização humana explícita, verificável e registrada.

    START -> receber_tarefa -> verificar_autorizacao -> publicar_codigo -> registrar_backlog -> concluir -> END

- `verificar_autorizacao`: falha fechada. Sem a autorização da pessoa (H2) nas aprovações da tarefa, nada é feito.
- `publicar_codigo`: com GITHUB_ESCRITA_REAL=1 e token com permissão Contents e Pull requests, faz o push no GitHub
  e abre o PR. Sem isso, publica a branch no espelho local e registra o PR em logs/prs_simuladas.json.
- `registrar_backlog`: as histórias aprovadas entram no backlog (e as issues são abertas, reais ou simuladas,
  pelo mesmo mecanismo com aprovação da etapa 1).
"""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime

import httpx
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.base.especialista import _no_receber_tarefa
from fabrica_agentica.config import CAMINHO_LOGS, GITHUB_REPO, apis_offline
from fabrica_agentica.esquemas import PlanoTrabalho
from fabrica_agentica.ferramentas import acoes, apis
from fabrica_agentica.ferramentas import repositorio as repo
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="entrega",
    titulo="Entrega",
    descricao="Depois da autorização humana, publica a branch, abre o pull request no repositório sandbox e registra as histórias no backlog (com as issues). Agente determinístico: não usa LLM.",
    skills=[
        Skill(id="abrir_pr", nome="Abrir pull request", descricao="Push da branch e PR (real com GITHUB_ESCRITA_REAL=1; senão, simulado no espelho local)"),
        Skill(id="registrar_backlog", nome="Registrar no backlog", descricao="Histórias aprovadas no backlog e issues no GitHub"),
    ],
    secao_quadro="entrega",
)


class EntregaNaoAutorizada(PermissionError):
    pass


def _entradas(estado: EstadoEspecialista) -> dict:
    return (estado.get("tarefa") or {}).get("entradas") or {}


def autorizacao(entradas: dict) -> dict | None:
    for a in reversed(entradas.get("aprovacoes") or []):
        if a.get("tipo") == "autorizacao_entrega":
            return a if a.get("decisao") == "autorizar" else None
    return None


def verificar_autorizacao(estado: EstadoEspecialista) -> dict:
    if autorizacao(_entradas(estado)) is None:
        raise EntregaNaoAutorizada("Entrega sem autorização humana (H2): nada foi publicado nem registrado.")
    return {"resultado": {}}


def _escrita_real() -> bool:
    return os.getenv("GITHUB_ESCRITA_REAL", "0").strip() == "1" and bool(apis._token_github()) and bool(GITHUB_REPO) and not apis_offline()


def _arquivo_prs_simulados():
    return CAMINHO_LOGS / "prs_simulados.json"


def publicar_codigo(estado: EstadoEspecialista) -> dict:
    entradas = _entradas(estado)
    codigo, documentacao = entradas.get("codigo") or {}, entradas.get("documentacao") or {}
    resultado = dict(estado.get("resultado") or {})
    if not codigo.get("branch"):
        resultado["pr"] = {"modo": "nao_se_aplica", "motivo": "demanda sem código (projeto sem repositório)"}
        return {"resultado": resultado}
    if not codigo.get("commit"):  # caso real (Qwen): o Gerador declarou arquivos, mas não commitou nada
        resultado["pr"] = {"modo": "nao_publicado", "branch": codigo["branch"],
                           "motivo": "o Gerador não produziu commit de código; um PR só com documentação descreveria algo que não existe"}
        return {"resultado": resultado}
    ws = repo.caminho_workspace((estado.get("tarefa") or {}).get("demanda_id", ""))
    branch = codigo["branch"]
    titulo = documentacao.get("titulo_pr") or f"feat: {branch.split('/', 1)[-1]}"
    corpo = (documentacao.get("descricao_pr") or "") + f"\n\n---\nAutorizado por: {(autorizacao(entradas) or {}).get('responsavel', 'humano')} (H2). " \
        "Gerado pela AI Software Factory (projeto acadêmico)."
    if _escrita_real():
        credencial = base64.b64encode(f"x-access-token:{apis._token_github()}".encode()).decode()
        env = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
               "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {credencial}"}  # o token não aparece na linha de comando
        repo._git("push", "-q", f"https://github.com/{GITHUB_REPO}.git", f"{branch}:{branch}", cwd=ws, env=env)
        resposta = httpx.post(f"https://api.github.com/repos/{GITHUB_REPO}/pulls", timeout=30,
                              headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {apis._token_github()}"},
                              json={"title": titulo, "head": branch, "base": "main", "body": corpo})
        resposta.raise_for_status()
        dados = resposta.json()
        resultado["pr"] = {"modo": "ao vivo", "numero": dados["number"], "url": dados["html_url"], "titulo": titulo, "branch": branch}
    else:
        repo._git("push", "-q", str(repo.espelho()), f"{branch}:{branch}", cwd=ws)  # o espelho local faz o papel do remoto
        existentes = json.loads(_arquivo_prs_simulados().read_text(encoding="utf-8")) if _arquivo_prs_simulados().exists() else []
        pr = {"numero": 2000 + len(existentes) + 1, "titulo": titulo, "branch": branch, "base": "main", "corpo": corpo[:2000],
              "commit": repo._git("rev-parse", "--short", branch, cwd=ws).strip(), "criado_em": datetime.now().isoformat(timespec="seconds")}
        CAMINHO_LOGS.mkdir(exist_ok=True)
        _arquivo_prs_simulados().write_text(json.dumps(existentes + [pr], ensure_ascii=False, indent=1), encoding="utf-8")
        resultado["pr"] = {"modo": "simulado", "numero": pr["numero"], "url": f"(simulado) PR #{pr['numero']}", "titulo": titulo, "branch": branch,
                           "publicado_em": "espelho local do sandbox"}
    return {"resultado": resultado}


def registrar_backlog(estado: EstadoEspecialista) -> dict:
    entradas = _entradas(estado)
    resultado = dict(estado.get("resultado") or {})
    especificacao, estimativa = entradas.get("especificacao") or {}, entradas.get("estimativa") or {}
    plano = especificacao.get("plano")
    if not plano:
        resultado["backlog"] = {"modo": "nao_se_aplica", "motivo": "sem plano de trabalho"}
        return {"resultado": resultado}
    sprint = estimativa.get("sprint_alvo") if estimativa.get("cabe_na_sprint") else None
    pendencia = acoes.propor_registro(PlanoTrabalho.model_validate(plano), especificacao.get("projeto") or "", sprint, abrir_issues=True)
    aprovador = (autorizacao(entradas) or {}).get("responsavel", "humano")
    registro = acoes.executar_registro(pendencia["pendencia_id"], aprovado_por=f"{aprovador} (H2, AI Software Factory)")
    resultado["backlog"] = {"sprint": sprint, "historias_criadas": registro["historias_criadas"],
                            "issues": [{k: i.get(k) for k in ("numero", "url", "modo")} for i in registro["issues"]]}
    return {"resultado": resultado}


def concluir(estado: EstadoEspecialista) -> dict:
    resultado = dict(estado.get("resultado") or {}) | {"autorizacao": autorizacao(_entradas(estado)), "escrita_real": _escrita_real()}
    return {"resultado": resultado, "messages": [AIMessage(content=json.dumps(resultado, ensure_ascii=False, default=str))]}


def construir() -> StateGraph:
    g = StateGraph(EstadoEspecialista)
    for nome, no in (("receber_tarefa", _no_receber_tarefa), ("verificar_autorizacao", verificar_autorizacao),
                     ("publicar_codigo", publicar_codigo), ("registrar_backlog", registrar_backlog), ("concluir", concluir)):
        g.add_node(nome, no)
    g.add_edge(START, "receber_tarefa")
    g.add_edge("receber_tarefa", "verificar_autorizacao")
    g.add_edge("verificar_autorizacao", "publicar_codigo")
    g.add_edge("publicar_codigo", "registrar_backlog")
    g.add_edge("registrar_backlog", "concluir")
    g.add_edge("concluir", END)
    return g


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)
