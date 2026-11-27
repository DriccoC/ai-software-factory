"""Agente Gerador de Código: implementa a especificação numa branch de trabalho do repositório sandbox.

Fluxo próprio: receber_tarefa -> preparar_workspace (clone do espelho + branch) -> ReAct com as ferramentas de
arquivo do workspace -> entregar (resumo estruturado) -> commitar.

`commitar` faz o commit e substitui a lista de arquivos alterados declarada pelo modelo pela lista real do
`git diff`: o que o Gerador diz ter feito é conferido contra o que de fato mudou (mitigação de decepção).
O push e o pull request não são feitos aqui: são do agente Entrega, depois da aprovação humana (fase 5).
"""

from __future__ import annotations

import json
import textwrap

from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.base.especialista import construir_especialista
from fabrica_agentica.config import modo_demo
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas import repositorio as repo
from fabrica_agentica.ferramentas.repositorio import FERRAMENTAS_WORKSPACE
from fabrica_agentica.mcp_servidores.cliente import ferramentas_de
from fabrica_agentica.memoria import store
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="gerador",
    titulo="Gerador de Código",
    descricao="Implementa a especificação e a decisão de arquitetura numa branch de trabalho do repositório sandbox, com código e testes (MAN-02). Só o PagaFacil tem repositório.",
    skills=[
        Skill(id="implementar_spec", nome="Implementar especificação", descricao="Código e testes para os critérios de aceite, numa branch nova"),
        Skill(id="aplicar_ajustes", nome="Aplicar ajustes", descricao="Corrige o código da branch conforme os pareceres de revisão"),
    ],
    secao_quadro="codigo",
)

SISTEMA = """Você é o agente Gerador de Código da AI Software Factory (NovaForja Software, empresa fictícia).
Implemente a especificação e a decisão de arquitetura recebidas no workspace da demanda (a branch de trabalho já existe).

Regras (MAN-02):
- Leia antes os arquivos existentes (listar_arquivos_workspace, ler_arquivo_workspace) e siga o estilo do projeto.
  Para achar onde uma regra já existe, use buscar_codigo_sandbox (busca semântica por função e classe na main).
- Python 3.12, anotações de tipo em funções públicas, testes pytest com dados construídos por fábrica.
- Configuração por variáveis de ambiente; nunca segredos no código; logs em JSON sem dados pessoais.
- Dependência nova só se a arquitetura pedir, e registrada no inventário de dependências do serviço.
- Escreva código E testes para cada critério de aceite.
- Edições pontuais com substituir_trecho_workspace; arquivos novos ou reescritas com escrever_arquivo_workspace.
- Mexa só na pasta do projeto indicada.
- Se a tarefa trouxer aprovações da pessoa com edições ou observações sobre o plano (entradas -> aprovacoes), elas
  prevalecem sobre a especificação.
Skill aplicar_ajustes: a crítica da rodada anterior (consenso, achados do Revisor, testes falhando do QA e achados da
Segurança) vem listada no texto da instrução e, completa, em entradas -> consenso e entradas -> pareceres no JSON da
tarefa. Corrija TODOS os bloqueantes, as falhas de teste e os achados críticos ou altos
e importantes, na ordem, lendo de novo cada arquivo antes de alterar. Não reescreva o que não foi apontado e diga em
`decisoes` como tratou cada achado (ou por que discordou).
Fora do seu escopo: rodar os testes (é do QA), fazer commit (o sistema faz ao final) e abrir pull request."""


class CodigoGerado(BaseModel):
    resumo: str = Field(description="O que foi implementado, em 1 a 3 frases")
    arquivos_alterados: list[str] = Field(description="Arquivos criados ou alterados (o sistema confere com o git)")
    testes_adicionados: list[str] = Field(description="Testes escritos, um por critério de aceite coberto")
    decisoes: list[str] = Field(description="Decisões de implementação tomadas")
    pendencias: list[str] = Field(description="O que ficou de fora ou precisa de confirmação")


def _dados(estado: EstadoEspecialista) -> tuple[str, dict, dict]:
    tarefa = estado.get("tarefa") or {}
    entradas = tarefa.get("entradas") or {}
    return tarefa.get("demanda_id", ""), entradas.get("demanda") or {}, entradas.get("especificacao") or {}


def preparar_workspace(estado: EstadoEspecialista) -> dict:
    demanda_id, demanda, especificacao = _dados(estado)
    projeto = especificacao.get("projeto") or demanda.get("projeto")
    pasta = repo.pasta_do_projeto(projeto)
    if not pasta:
        raise ValueError(f"O projeto {projeto!r} não tem repositório no sandbox: o Gerador só atende {sorted(repo.PASTAS_DOS_PROJETOS)}.")
    tarefa = estado.get("tarefa") or {}
    entradas = tarefa.get("entradas") or {}
    critica = (entradas.get("consenso") or {}).get("decisao") == "ajustar" or any(
        (p or {}).get("achados") or (p or {}).get("falhas_suite") for p in (entradas.get("pareceres") or {}).values())
    if tarefa.get("skill") == "aplicar_ajustes" and not critica:
        # contrato violado: ajustar sem a crítica seria reescrever às cegas
        raise ValueError("Tarefa aplicar_ajustes sem a crítica da qualidade (entradas.consenso e entradas.pareceres).")
    branch = repo.nome_branch(demanda_id, demanda.get("texto", "demanda"))
    ws = repo.preparar_workspace(demanda_id, branch)
    if modo_demo():
        _implementar_demo(ws, pasta, especificacao, ajustar=(estado.get("tarefa") or {}).get("skill") == "aplicar_ajustes")
    return {"messages": [HumanMessage(content=f"WORKSPACE PRONTO: branch {branch}; pasta do projeto: {pasta}/. Implemente aqui.")]}


def commitar(estado: EstadoEspecialista) -> dict:
    demanda_id, demanda, _ = _dados(estado)
    ws = repo.caminho_workspace(demanda_id)
    resultado = dict(estado.get("resultado") or {})
    tarefa = estado.get("tarefa") or {}
    iteracao = (tarefa.get("entradas") or {}).get("iteracao")
    if tarefa.get("skill") == "aplicar_ajustes":
        titulo = f"fix: aplica os ajustes da revisão (iteração {iteracao})"
    else:
        titulo = "feat: " + (resultado.get("resumo") or demanda.get("texto", "implementação"))[:62].rstrip(".")
    corpo = "\n".join(f"- {d}" for d in resultado.get("decisoes", []))
    commit = repo.commitar(ws, f"{titulo}\n\n{corpo}\n\nDemanda {demanda_id}. Gerado pelo agente Gerador (AI Software Factory).")
    real = repo.diff(ws)
    declarados = set(resultado.get("arquivos_alterados", []))
    resultado.update({
        "branch": repo._git("rev-parse", "--abbrev-ref", "HEAD", cwd=ws).strip(),
        "commit": commit,
        "arquivos_alterados": real["arquivos"],
        "declarados_sem_alteracao": sorted(declarados - set(real["arquivos"])),
        "estatistica": real["estatistica"],
        "patch": real["patch"],
        "patch_truncado": real["patch_truncado"],
        "workspace": str(ws),
        "iteracao": iteracao,
    })
    return {"resultado": resultado, "messages": [AIMessage(content=json.dumps(resultado, ensure_ascii=False))]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, [*FERRAMENTAS_WORKSPACE, *ferramentas_de(["buscar_codigo_sandbox"])], CodigoGerado,
                                  nos_preparo=[("preparar_workspace", preparar_workspace)], pos_entrega=commitar,
                                  memoria=[("LIÇÕES DO PORTÃO DE QUALIDADE NESTE PROJETO (não repita estes erros)", store.NS_PADROES)])


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)


# ------------------------------------------------------------------- modo demonstração (sem chave)
def _implementar_demo(ws, pasta: str, especificacao: dict, ajustar: bool = False) -> None:
    """Implementação roteirizada: um módulo e um teste que passa, para o fluxo rodar sem LLM.

    A primeira versão traz um import sem uso (ruff F401), de propósito: o Revisor reprova pela análise estática
    e a versão de ajuste corrige. Assim o laço de reflexão é exercitado de forma determinística no modo demo."""
    historias = (especificacao.get("plano") or {}).get("historias") or [{"titulo": "Funcionalidade demonstrativa"}]
    nome = repo.slug(historias[0]["titulo"], palavras=3).replace("-", "_") or "funcionalidade"
    for sub in ("app", "tests"):  # pastas vazias não vão para o git: garante que existam no clone
        (ws / pasta / sub).mkdir(parents=True, exist_ok=True)
    (ws / pasta / "app" / f"{nome}.py").write_text(textwrap.dedent(f'''\
        """{historias[0]["titulo"]} (gerado em modo demonstração)."""

        from __future__ import annotations
        {"" if ajustar else "import os"}

        def descrever() -> str:
            return {historias[0]["titulo"]!r}
        '''), encoding="utf-8")
    (ws / pasta / "tests" / f"test_{nome}.py").write_text(textwrap.dedent(f'''\
        from app.{nome} import descrever


        def test_descrever() -> None:
            assert descrever().startswith("Como")
        '''), encoding="utf-8")


@roteiro.registrar_estruturador("CodigoGerado")
def _codigo_demo(texto: str) -> dict:
    return {"resumo": "[modo demonstração] Módulo e teste gerados para a primeira história.", "arquivos_alterados": [],
            "testes_adicionados": ["test_descrever"], "decisoes": ["Implementação roteirizada do modo demonstração"], "pendencias": []}
