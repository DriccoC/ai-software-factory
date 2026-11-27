"""Cartão de agente da fábrica: o que vai para o Agent Card A2A e para o registro do supervisor.

O Agent Card nativo do Agent Server publica nome, descrição, URL, modos e esquema de entrada, mas uma
única skill por assistant. As skills da fábrica vão em `metadata.fabrica` do assistant
(scripts/registrar_agentes.py) e o registro do supervisor junta as duas fontes.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class Skill(BaseModel):
    id: str
    nome: str
    descricao: str
    atende: list[str] = Field(default_factory=list, description="Capacidades que a skill reivindica no grafo do Agent Router, "
                              "como pares 'ação:recurso' (ex.: 'implementar:funcionalidade'). Vazio: a skill só é acionada "
                              "pelo controlador do quadro, não por uma mensagem da pessoa")


class CartaoAgente(BaseModel):
    nome: str = Field(description="graph_id no langgraph.json e autor das escritas no quadro")
    titulo: str
    descricao: str
    skills: list[Skill]
    secao_quadro: str = Field(description="A seção do quadro que este agente escreve")
    papel_modelo: str = Field(default="agente", description="Papel do criar_llm: agente (Sonnet) ou auxiliar (Haiku)")

    def metadata_a2a(self) -> dict:
        return {"fabrica": {"skills": [s.model_dump() for s in self.skills], "secao_quadro": self.secao_quadro, "titulo": self.titulo}}

    def para_roteador(self) -> str:
        skills = "; ".join(f"{s.id} ({s.descricao})" for s in self.skills)
        return f"- {self.nome}: {self.descricao} Skills: {skills}. Escreve em: {self.secao_quadro}."
