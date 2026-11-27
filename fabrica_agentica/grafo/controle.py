"""Controlador do Blackboard (F7.2): escolhe quem contribui a seguir pelo estado do quadro, sem LLM.

No padrão Blackboard Knowledge Hub (cap. 5), as fontes de conhecimento não se chamam entre si: postam no quadro, e
um controlador decide, a cada ciclo, quem pode contribuir. Aqui, cada fonte (um especialista ou um passo humano)
declara três coisas:

- **gatilho:** quando pode contribuir, como uma condição sobre o estado do quadro (`executavel` no supervisor);
- **lê:** as seções do quadro de que depende (o contrato de leitura, `LEITURAS`);
- **escreve:** a seção em que contribui.

Cada ciclo do controlador tem três etapas:

1. **Seleção:** as fontes cujo gatilho é verdadeiro agora (as elegíveis).
2. **Dependência:** uma elegível espera se lê uma seção que outra elegível vai escrever, porque o insumo dela ainda vai
   mudar. Exemplo: com a especificação pronta, Arquiteto e Estimador são elegíveis, mas o Estimador lê a arquitetura;
   então ele espera o Arquiteto.
3. **Resolução de conflito:** entre as que sobram, vence a de maior prioridade (a ordem do processo de software).

Substitui o "Agent Router" do meio do fluxo da versão 1, em que um LLM escolhia o próximo passo a partir de dez regras
de ordem. Nas 69 decisões medidas na fase 6, ele escolheu sempre o que a ordem padrão escolheria, a cerca de 1.420
tokens e 7 a 8 s por decisão. O controlador decide igual, sem LLM, e cada decisão fica explicada no registro da rota:
quem era elegível, quem esperou e por quê.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class FonteConhecimento:
    nome: str
    le: frozenset[str]
    escreve: frozenset[str]
    prioridade: int  # menor primeiro: a ordem do processo de software, usada só para desempatar


@dataclass
class Selecao:
    escolhido: str  # nome da fonte, ou "concluir"
    elegiveis: list[str]
    aguardando: dict[str, list[str]]  # fonte elegível -> seções que ela espera outra fonte escrever
    motivo: str

    def registro(self) -> dict:
        return {"elegiveis": self.elegiveis, "aguardando": self.aguardando, "justificativa": self.motivo}


def selecionar(fontes: list[FonteConhecimento], gatilho: Callable[[str, dict], bool], situacao: dict) -> Selecao:
    elegiveis = sorted((f for f in fontes if gatilho(f.nome, situacao)), key=lambda f: f.prioridade)
    if not elegiveis:
        return Selecao("concluir", [], {}, "nenhuma fonte de conhecimento tem o gatilho ativo: a demanda converge")
    escritas = {f.nome: f.escreve for f in elegiveis}
    aguardando = {}
    for fonte in elegiveis:
        pendentes = sorted(secao for outra, escreve in escritas.items() if outra != fonte.nome for secao in escreve & fonte.le)
        if pendentes:
            aguardando[fonte.nome] = pendentes
    prontas = [f for f in elegiveis if f.nome not in aguardando] or elegiveis  # ciclo de dependência: desempata pela prioridade
    escolhida = prontas[0]
    motivo = f"{escolhida.nome}: gatilho ativo"
    if len(elegiveis) > 1:
        outras = [f.nome for f in elegiveis if f.nome != escolhida.nome]
        motivo += f"; também elegíveis: {', '.join(outras)}"
        if aguardando:
            motivo += "; " + "; ".join(f"{n} espera {', '.join(s)}" for n, s in aguardando.items())
        if len(prontas) > 1:
            motivo += "; desempate pela prioridade do processo"
    return Selecao(escolhida.nome, [f.nome for f in elegiveis], aguardando, motivo)
