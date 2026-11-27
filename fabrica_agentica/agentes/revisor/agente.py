"""Agente Revisor de Código: avalia a branch do Gerador e devolve um parecer estruturado.

É o "avaliador" do laço de reflexão (padrão Reflexion): o Gerador age, o Revisor critica, e a crítica volta
ao Gerador como memória da próxima tentativa. O julgamento do modelo não é a única fonte: depois da entrega,
`conferir_lint` roda o ruff e acrescenta os erros como achados bloqueantes. Um parecer "aprovado" com
erro de lint é convertido em reprovado e marcado `aprovacao_corrigida_pelo_lint`.
"""

from __future__ import annotations

import json
from typing import Literal, Optional

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.base.especialista import construir_especialista
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas import repositorio as repo
from fabrica_agentica.ferramentas.repositorio import FERRAMENTAS_REVISAO
from fabrica_agentica.mcp_servidores.cliente import ferramentas_de
from fabrica_agentica.memoria import store
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="revisor",
    titulo="Revisor de Código",
    descricao="Revisa a branch do Gerador contra a especificação, a arquitetura e o MAN-02 (padrões, bugs, testes) e devolve um parecer estruturado com achados e correções.",
    skills=[Skill(id="revisar_diff", nome="Revisar diff", descricao="Parecer aprovado/reprovado com achados por severidade, incluindo análise estática (ruff)")],
    secao_quadro="pareceres.revisor",
)

SISTEMA = """Você é o agente Revisor de Código da AI Software Factory (NovaForja Software, empresa fictícia).
Revise a branch de trabalho da demanda e devolva um parecer estruturado.

Como trabalhar:
1. Veja o que mudou com diff_da_branch e leia os arquivos relevantes inteiros (ler_arquivo_workspace).
2. Rode analisar_lint_workspace: todo erro de lint é bloqueante (MAN-02 exige ruff limpo).
3. Confira contra a especificação (critérios de aceite) e a decisão de arquitetura recebidas: o que foi pedido
   está implementado? cada critério tem teste? há bug, falha de segurança óbvia, segredo no código, log com dado pessoal?
4. Consulte o manual (buscar_manual_engenharia) quando precisar citar a regra.

Severidades: "bloqueante" (impede aprovar: bug, critério não implementado, lint, segurança), "importante" (corrigir
nesta iteração se possível) e "sugestao". Aprove só se não houver bloqueante. Para cada achado, diga o arquivo, a
regra, o problema e a correção sugerida de forma que o Gerador consiga aplicar sem adivinhar.
Fora do seu escopo: alterar o código (você só lê) e rodar os testes (é do QA)."""


class Achado(BaseModel):
    arquivo: str
    linha: Optional[int] = None
    severidade: Literal["bloqueante", "importante", "sugestao"]
    regra: str = Field(description="Regra ou critério violado, ex.: 'MAN-02 §1', 'critério de aceite 2', 'ruff F821'")
    descricao: str
    correcao_sugerida: str


class ParecerRevisao(BaseModel):
    aprovado: bool = Field(description="true só se não houver achado bloqueante")
    resumo: str
    achados: list[Achado]
    criterios_sem_teste: list[str] = Field(default_factory=list, description="Critérios de aceite sem teste correspondente")
    confianca: float = Field(description="Confiança no parecer, de 0 a 1")


def conferir_lint(estado: EstadoEspecialista) -> dict:
    """Análise estática determinística depois do parecer do modelo: o lint entra como fato, não como opinião."""
    tarefa = estado.get("tarefa") or {}
    parecer = dict(estado.get("resultado") or {})
    pasta = repo.pasta_da_tarefa(tarefa)
    ws = repo.caminho_workspace(tarefa.get("demanda_id", ""))
    verificou = bool(pasta and (ws / ".git").exists())
    erros = repo.lint(ws, pasta) if verificou else []
    achados = list(parecer.get("achados") or [])
    if not verificou:  # falha fechada: sem o lint, o Revisor não aprova
        achados.append({"arquivo": "-", "linha": None, "severidade": "bloqueante", "regra": "contrato",
                        "descricao": "Análise estática não executada (projeto ou workspace não localizado).",
                        "correcao_sugerida": "Conferir o contrato da tarefa (especificação e código)."})
    ja_citados = {(a.get("arquivo"), a.get("linha"), (a.get("regra") or "").split()[-1]) for a in achados}
    for e in erros:
        if (e["arquivo"], e["linha"], e["codigo"]) not in ja_citados:
            achados.append({"arquivo": e["arquivo"], "linha": e["linha"], "severidade": "bloqueante", "regra": f"ruff {e['codigo']}",
                            "descricao": e["mensagem"], "correcao_sugerida": f"Corrigir o erro {e['codigo']} apontado pelo ruff."})
    bloqueantes = [a for a in achados if a.get("severidade") == "bloqueante"]
    aprovado_pelo_modelo = bool(parecer.get("aprovado"))
    parecer.update({
        "achados": achados,
        "aprovado": aprovado_pelo_modelo and not bloqueantes,
        "aprovacao_corrigida_pelo_lint": aprovado_pelo_modelo and bool(bloqueantes),
        "lint": {"ferramenta": "ruff", "erros": len(erros)},
        "bloqueantes": len(bloqueantes),
        "iteracao": (tarefa.get("entradas") or {}).get("iteracao"),
    })
    return {"resultado": parecer, "messages": [AIMessage(content=json.dumps(parecer, ensure_ascii=False))]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, [*FERRAMENTAS_REVISAO, *ferramentas_de(["buscar_manual_engenharia"])], ParecerRevisao, pos_entrega=conferir_lint,
                                  memoria=[("PROBLEMAS QUE JÁ APARECERAM NESTE PROJETO (confira se voltaram)", store.NS_PADROES)])


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("ParecerRevisao")
def _parecer_demo(texto: str) -> dict:
    # o modelo roteirizado aprova; quem decide de fato é o lint em conferir_lint
    return {"aprovado": True, "resumo": "[modo demonstração] Revisão roteirizada; a análise estática decide.", "achados": [],
            "criterios_sem_teste": [], "confianca": 0.6}
