"""Identificação dos agentes no tracing do LangSmith (F6.3).

Toda execução leva uma tag `agente:<nome>` e metadados que permitem achar no LangSmith o que cada agente fez numa
demanda, nos dois transportes:

- Supervisor: o trace raiz tem `thread_id` = thread da conversa. O LangSmith agrupa os traces raiz por esse metadado
  na aba Threads, então cada conversa da interface vira uma thread.
- Especialista no transporte local: a execução fica ANINHADA no trace do supervisor (herda os callbacks do nó que
  delegou), com a tag do agente e os metadados `demanda_id`, `skill` e `a2a_context_id`. Uma demanda inteira fica
  num trace só, com a trajetória completa.
- Especialista no transporte A2A: cada tarefa é um trace raiz no Agent Server dos especialistas, com
  `thread_id` = `contextId` do A2A (o Agent Server faz esse mapeamento). As tags vêm do próprio grafo publicado
  (`para_servidor`), porque as da configuração do assistant não chegam aos traces. Como o `contextId` é derivado
  da demanda e do agente (uuid5, ver agentes/base/contrato.py), os traces de uma demanda se acham pelo `thread_id`
  sem consultar nada além do id da demanda: `contextos_da_demanda(demanda_id)`.
"""

from __future__ import annotations

from typing import Any, Optional

TAG_FABRICA = "fabrica"


def tags_do_agente(agente: str, *extras: str) -> list[str]:
    return [TAG_FABRICA, f"agente:{agente}", *[e for e in extras if e]]


def config_supervisor(thread_id: str, transporte: str = "local", callbacks: Optional[list] = None) -> dict:
    from fabrica_agentica.config import provedor

    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 80, "callbacks": callbacks or [],
            "run_name": "tech_lead", "tags": tags_do_agente("tech_lead"),
            "metadata": {"thread_id": thread_id, "agente": "tech_lead", "transporte": transporte, "provedor": provedor()}}


def config_especialista(agente: str, context_id: str, tarefa: Any = None, callbacks: Optional[list] = None) -> dict:
    """Config do subgrafo do especialista no transporte local.

    `callbacks=None` não é passado adiante: assim o subgrafo herda os callbacks do nó do supervisor que delegou
    e o trace fica aninhado. Uma lista explícita (ex.: testes) substitui a herança."""
    if isinstance(tarefa, dict):
        skill, demanda_id = tarefa.get("skill"), tarefa.get("demanda_id")
    else:
        skill, demanda_id = getattr(tarefa, "skill", None), getattr(tarefa, "demanda_id", None)
    config: dict = {"configurable": {"thread_id": context_id}, "recursion_limit": 60, "run_name": agente,
                    "tags": tags_do_agente(agente, f"skill:{skill}" if skill else ""),
                    "metadata": {"agente": agente, "skill": skill, "demanda_id": demanda_id, "a2a_context_id": context_id}}
    if callbacks is not None:
        config["callbacks"] = callbacks
    return config


def para_servidor(grafo, agente: str):
    """Grafo publicado no Agent Server com a identificação do agente embutida.

    Erro de produção achado no monitoramento (F6.8): as tags gravadas na configuração do assistant
    (PATCH /assistants) não chegam aos traces das runs no `langgraph dev`, e os traces do A2A saíam sem tag
    nenhuma. Com a configuração no próprio grafo compilado (`with_config`), toda run herda a tag e o metadado."""
    return grafo.with_config(tags=tags_do_agente(agente), metadata={"agente": agente}, run_name=agente)


def contextos_da_demanda(demanda_id: str, agentes: Optional[list[str]] = None) -> dict[str, str]:
    """contextId (= thread_id no Agent Server e no LangSmith) de cada especialista numa demanda."""
    from fabrica_agentica.a2a.transporte import ESPECIALISTAS
    from fabrica_agentica.agentes.base.contrato import contexto_a2a

    return {a: contexto_a2a(demanda_id, a) for a in (agentes or ESPECIALISTAS)}
