"""AgentTool (F7.5): um agente da fábrica embrulhado como ferramenta LangChain.

É o padrão de subagentes que a LangChain recomenda depois de descontinuar o `langgraph-supervisor`: quem coordena
chama o subordinado como uma ferramenta, e o subordinado devolve só o resultado. Cada AgentTool tem:

- **nome e descrição** tirados do Agent Card do agente;
- **esquema de entrada** gerado do Agent Card: `skill` restrita às skills que o cartão publica, mais a instrução, a
  fatia do quadro (`entradas`) e a demanda;
- **transporte** com o watchdog da F7.3: o mesmo AgentTool chama o agente como subgrafo local ou por A2A.

`chamar(...)` devolve a `RespostaAgente` completa, para quem coordena por um grafo (o Tech Lead e os líderes de
célula). `invoke({...})`, a interface de ferramenta, devolve o JSON da resposta, para um agente que chame ferramentas.
"""

from __future__ import annotations

from typing import Any, Callable, Literal, Optional

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field, create_model

from fabrica_agentica.agentes.base.cartao import CartaoAgente
from fabrica_agentica.agentes.base.contrato import RespostaAgente, TarefaA2A


def esquema_do_cartao(cartao: CartaoAgente) -> type[BaseModel]:
    skills = tuple(s.id for s in cartao.skills)
    return create_model(
        f"Entrada_{cartao.nome}",
        demanda_id=(str, Field(description="Identificador da demanda na fábrica")),
        skill=(Literal[skills], Field(description="Skill do Agent Card: " + "; ".join(f"{s.id} ({s.descricao})" for s in cartao.skills))),
        instrucao=(str, Field(description="O que o agente deve fazer, em linguagem natural")),
        entradas=(dict, Field(default_factory=dict, description="Fatia do quadro que o contrato do agente permite ler")),
    )


class AgentTool(BaseTool):
    cartao: CartaoAgente
    obter_transporte: Callable[[], Any]

    def __init__(self, cartao: CartaoAgente, obter_transporte: Callable[[], Any], **kwargs: Any) -> None:
        skills = "; ".join(f"{s.id}: {s.descricao}" for s in cartao.skills)
        super().__init__(name=cartao.nome, description=f"{cartao.titulo}. {cartao.descricao} Skills: {skills}.",
                         args_schema=esquema_do_cartao(cartao), cartao=cartao, obter_transporte=obter_transporte, **kwargs)

    def chamar(self, demanda_id: str, skill: str, instrucao: str, entradas: Optional[dict] = None, tentativa: int = 1,
               ao_evento: Optional[Callable] = None) -> RespostaAgente:
        ids = [s.id for s in self.cartao.skills]
        if skill not in ids:
            raise ValueError(f"{self.cartao.nome} não publica a skill {skill!r} (skills: {', '.join(ids)})")
        tarefa = TarefaA2A(demanda_id=demanda_id, skill=skill, entradas=entradas or {}, tentativa=tentativa)
        return self.obter_transporte().enviar(self.cartao.nome, instrucao, tarefa, ao_evento=ao_evento)

    def retomar(self, resposta: Any, context_id: str, task_id: Optional[str] = None, ao_evento: Optional[Callable] = None) -> RespostaAgente:
        return self.obter_transporte().retomar(self.cartao.nome, resposta, context_id=context_id, task_id=task_id, ao_evento=ao_evento)

    def _run(self, demanda_id: str, skill: str, instrucao: str, entradas: Optional[dict] = None, run_manager: Any = None) -> str:
        return self.chamar(demanda_id, skill, instrucao, entradas).model_dump_json()
