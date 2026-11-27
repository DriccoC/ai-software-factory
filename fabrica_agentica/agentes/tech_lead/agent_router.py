"""Agent Router da entrada (F7.2): intenção estruturada mais grafo de capacidades, como no padrão do livro (cap. 5).

1. **Extração semântica:** um LLM com esquema rígido traduz a mensagem em AÇÃO (o que a pessoa quer que a fábrica
   faça) e RECURSO (sobre o quê), mais as entidades (projeto, sprint, pacote, versão...).
2. **Roteamento restrito pelo grafo:** o par (ação, recurso) é procurado no grafo de capacidades montado a partir dos
   Agent Cards (`Skill.atende`). Com caminho, a mensagem vai para a skill que o reivindica. Sem caminho, é recusada
   como não suportada, e nada é executado.

Por que separar verbo e substantivo (erro de roteamento da fase 6): o classificador anterior escolhia entre
intenções que misturavam os dois ("planejar_demanda", "checar_dependencia", "consultar_backlog"). "Quero validar os
tokens com a pyjwt 2.8.0" disputava entre o verbo (implementar) e o assunto (dependência) e caía na consulta. Aqui o
assunto não decide o destino: quem decide é a ação, e o recurso só escolhe entre as capacidades daquela ação.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

from pydantic import BaseModel, Field

from fabrica_agentica.config import criar_llm
from fabrica_agentica.memoria.intencao import projeto_canonico, projeto_citado

Acao = Literal["implementar", "corrigir", "consultar", "verificar", "conversar"]
Recurso = Literal["funcionalidade", "backlog", "sprint", "norma", "dependencia", "conversa"]


class IntencaoRoteavel(BaseModel):
    """Intenção estruturada de uma mensagem: o que a pessoa quer que a fábrica faça, sobre o quê, e as entidades."""

    acao: Acao = Field(description=(
        "O que a pessoa quer que a fábrica FAÇA. implementar: construir ou mudar algo no produto (funcionalidade, tela, "
        "endpoint, relatório, integração, regra), mesmo que a mensagem cite biblioteca, versão, dados ou relatório. "
        "corrigir: consertar um defeito que já existe. consultar: obter uma informação agora, sem construir nada. "
        "verificar: checar se uma biblioteca ou versão é segura ou adequada, sem pedir implementação. "
        "conversar: cumprimento, agradecimento ou assunto fora do desenvolvimento de software."))
    recurso: Recurso = Field(description=(
        "Sobre o que é o pedido. funcionalidade: algo do produto. backlog: histórias, bugs, issues, pontos e pessoas do "
        "time. sprint: capacidade, saldo e alocação de sprint. norma: regras do manual de engenharia (revisão, deploy, "
        "branches, testes). dependencia: bibliotecas, pacotes e versões. conversa: nenhum dos anteriores."))
    projeto: Optional[str] = Field(default=None, description="Projeto citado: Portal, PagaFacil ou AppCampo")
    sprint: Optional[int] = Field(default=None, description="Número da sprint citada")
    pacote: Optional[str] = Field(default=None, description="Pacote ou biblioteca citada")
    versao: Optional[str] = Field(default=None, description="Versão de pacote citada")
    pessoa: Optional[str] = Field(default=None, description="Integrante do time citado pelo nome")


# o Tech Lead ReAct da fase 1 (caminho de consulta) recebe a intenção no vocabulário antigo
INTENCAO_DA_CONSULTA = {"backlog": "consultar_backlog", "sprint": "consultar_backlog", "funcionalidade": "consultar_backlog",
                        "norma": "consultar_padrao", "dependencia": "checar_dependencia", "conversa": "conversa_geral"}
EXEMPLOS = """Exemplos (não são da sua mensagem):
- "Quero exportar as faturas em CSV no Portal" -> implementar, funcionalidade
- "Quero gerar o PDF do contrato com a biblioteca reportlab" -> implementar, funcionalidade
- "O botão de pagar não responde no Safari" -> corrigir, funcionalidade
- "Quantos pontos o time entregou na última sprint?" -> consultar, sprint
- "A requests 2.19 tem vulnerabilidade?" -> verificar, dependencia
- "Preciso de aprovação de quantas pessoas para fazer merge?" -> consultar, norma"""


@dataclass
class Rota:
    agente: Optional[str]
    skill: Optional[str]
    intencao: IntencaoRoteavel
    entidades: dict = field(default_factory=dict)
    motivo: str = ""

    @property
    def suportada(self) -> bool:
        return self.skill is not None

    @property
    def intencao_legada(self) -> str:
        if self.skill == "atender_demanda":
            return "planejar_demanda"
        return INTENCAO_DA_CONSULTA.get(self.intencao.recurso, "conversa_geral")


def grafo_de_capacidades(cartoes) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """(ação, recurso) -> [(agente, skill)], a partir das capacidades que cada skill reivindica no Agent Card."""
    grafo: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for cartao in cartoes:
        for skill in cartao.skills:
            for capacidade in skill.atende:
                acao, recurso = capacidade.split(":", 1)
                grafo.setdefault((acao, recurso), []).append((cartao.nome, skill.id))
    return grafo


def extrair_intencao(mensagem: str, entidades: Optional[dict] = None) -> IntencaoRoteavel:
    contexto = f"Entidades já conhecidas na conversa: {entidades}" if entidades else "Sem contexto anterior."
    intencao = criar_llm("auxiliar").with_structured_output(IntencaoRoteavel, method="json_schema").invoke(
        "Extraia a intenção da MENSAGEM: a ação (o que a pessoa quer que a fábrica de software faça), o recurso (sobre o "
        "quê) e as entidades citadas. Decida a ação pelo que a pessoa quer que aconteça, não pelos assuntos citados: pedir "
        "uma funcionalidade nova que usa uma biblioteca é implementar, não verificar.\n\n"
        f"{EXEMPLOS}\n\n{contexto}\n\nMENSAGEM: {mensagem}"
    )
    # o projeto citado pelo nome não depende do LLM (erro 7 da fase 6); nome fora da lista é descartado
    intencao.projeto = projeto_canonico(intencao.projeto) or projeto_citado(mensagem)
    return intencao


def rotear(mensagem: str, cartoes, entidades: Optional[dict] = None) -> Rota:
    intencao = extrair_intencao(mensagem, entidades)
    novas = {k: v for k, v in intencao.model_dump(exclude={"acao", "recurso"}).items() if v not in (None, "")}
    caminhos = grafo_de_capacidades(cartoes).get((intencao.acao, intencao.recurso), [])
    if not caminhos:
        return Rota(None, None, intencao, {**(entidades or {}), **novas},
                    f"nenhum agente reivindica a capacidade ({intencao.acao}, {intencao.recurso})")
    agente, skill = caminhos[0]
    return Rota(agente, skill, intencao, {**(entidades or {}), **novas},
                f"({intencao.acao}, {intencao.recurso}) -> {agente}.{skill} pelo grafo de capacidades")


# ------------------------------------------------------------------- modo demonstração (sem chave)
def _registrar_demo() -> None:
    from fabrica_agentica.demo import roteiro

    pares = {"planejar_demanda": ("implementar", "funcionalidade"), "consultar_backlog": ("consultar", "backlog"),
             "checar_dependencia": ("verificar", "dependencia"), "consultar_padrao": ("consultar", "norma"),
             "conversa_geral": ("conversar", "conversa")}

    @roteiro.registrar_estruturador("IntencaoRoteavel")
    def _intencao_demo(texto: str) -> dict:
        base = roteiro.ESTRUTURADORES["IntencaoEntidades"](texto)
        acao, recurso = pares.get(base.get("intencao"), ("conversar", "conversa"))
        return {"acao": acao, "recurso": recurso, **{k: base.get(k) for k in ("projeto", "sprint", "pacote", "versao", "pessoa")}}


_registrar_demo()
