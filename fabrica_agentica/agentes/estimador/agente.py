"""Agente Estimador: confere a estimativa, calcula a capacidade da sprint e sugere a alocação do time."""

from __future__ import annotations

import json
import re
from typing import Optional

from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.base.especialista import construir_especialista, ultimo_resultado_de_ferramenta
from fabrica_agentica.demo import roteiro
from fabrica_agentica.mcp_servidores.cliente import ferramentas_de
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="estimador",
    titulo="Estimador",
    descricao="Confere a estimativa das histórias (MAN-06), calcula a capacidade da sprint pela fórmula do manual e sugere quem do time assume cada história.",
    skills=[
        Skill(id="estimar_esforco", nome="Estimar esforço", descricao="Total de pontos, saldo da sprint e se o plano cabe"),
        Skill(id="sugerir_alocacao", nome="Sugerir alocação", descricao="Quem do time assume cada história, com justificativa"),
    ],
    secao_quadro="estimativa",
    papel_modelo="auxiliar",
)

SISTEMA = """Você é o agente Estimador da AI Software Factory (NovaForja Software, empresa fictícia).
Responsabilidades:
1. Conferir as estimativas das histórias recebidas: Fibonacci, no máximo 8 pontos por história (MAN-06 §2).
2. Calcular a capacidade da sprint alvo SEMPRE com calcular_capacidade_sprint (nunca de cabeça). Se a demanda citar
   integrante ausente (férias, licença, afastamento), passe o nome em remover_integrantes. Copie capacidade_liquida e
   saldo_disponivel do resultado da ferramenta para os campos da estimativa. Se o projeto não tiver sprint planejada, use
   a sprint em andamento para mostrar o saldo e recomende backlog ou próxima sprint.
3. Dizer se o total cabe no saldo disponível.
4. Sugerir quem assume cada história, consultando com consultar_backlog_sql os desenvolvedores (papel, senioridade) e
   as alocações da sprint.
Fora do seu escopo: alterar as histórias, escolher a arquitetura e escrever código."""


class AlocacaoHistoria(BaseModel):
    historia: str
    pontos: int
    responsavel: str
    justificativa: str


class Estimativa(BaseModel):
    projeto: str
    sprint_alvo: Optional[int] = Field(description="Número da sprint considerada, ou null se a recomendação for o backlog")
    total_pontos: int
    capacidade_liquida: Optional[int] = None
    saldo_disponivel: Optional[int] = None
    cabe_na_sprint: bool
    recomendacao: str
    alocacoes: list[AlocacaoHistoria]
    alertas: list[str] = Field(default_factory=list, description="Histórias acima de 8 pontos, saldo negativo, ausências etc.")


AUSENCIA = re.compile(r"f[ée]rias|licen[çc]a|ausen|afastad|folga", re.IGNORECASE)


def _argumentos_da_ultima_capacidade(mensagens) -> Optional[dict]:
    for m in reversed(mensagens):
        for chamada in reversed(getattr(m, "tool_calls", None) or []):
            if chamada.get("name") == "calcular_capacidade_sprint":
                return chamada.get("args") or {}
    return None


def conferir_origem_dos_numeros(estado: EstadoEspecialista) -> dict:
    """Guardrail contra decepção: capacidade e saldo só valem se vierem de `calcular_capacidade_sprint` nesta conversa.

    Caso real (Qwen 2.5 14B, fase 5): o modelo deu o saldo de uma sprint sem chamar a ferramenta, tirando o número de um
    exemplo do prompt. Aqui o número declarado é comparado com o da ferramenta; sem ferramenta, ou com número diferente,
    o valor da ferramenta prevalece (ou o campo fica vazio) e o artefato leva um alerta.

    Furo achado na avaliação da fase 6 (F6.8): o modelo chamava a ferramenta, deixava os campos vazios e escrevia os
    números só no texto da recomendação. Sem nada declarado, a conferência passava "vazia" (`numeros_conferidos` True
    sem conferir nada). Agora o campo vazio recebe o valor da ferramenta, e só conta como conferido o que a ferramenta
    calculou. Também se confere se uma ausência citada na demanda (férias, licença) foi descontada da capacidade."""
    estimativa = dict(estado.get("resultado") or {})
    mensagens = estado["messages"]
    calculo = ultimo_resultado_de_ferramenta(mensagens, "calcular_capacidade_sprint")
    apurados = calculo or {}
    corrigidos, preenchidos, alertas = [], [], []
    for campo in ("capacidade_liquida", "saldo_disponivel"):
        declarado, apurado = estimativa.get(campo), apurados.get(campo)
        if declarado is None and apurado is not None:
            estimativa[campo] = apurado
            preenchidos.append(f"{campo}={apurado}")
        elif declarado is not None and declarado != apurado:
            corrigidos.append(f"{campo}: declarado {declarado}, " + (f"ferramenta {apurado}" if apurado is not None else "sem cálculo da ferramenta"))
            estimativa[campo] = apurado
    if corrigidos:
        alertas.append("Números corrigidos pela conferência com a ferramenta: " + "; ".join(corrigidos))
    if preenchidos:
        alertas.append("Números preenchidos com o cálculo da ferramenta (o modelo deixou os campos vazios): " + ", ".join(preenchidos))
    texto_tarefa = " ".join(str(m.content) for m in mensagens if isinstance(m, HumanMessage))
    argumentos = _argumentos_da_ultima_capacidade(mensagens)
    ausencia_ignorada = bool(AUSENCIA.search(texto_tarefa)) and argumentos is not None and not argumentos.get("remover_integrantes")
    if ausencia_ignorada:
        alertas.append("A demanda cita ausência de integrante, mas a capacidade foi calculada com o time completo: "
                       "recalcular com remover_integrantes antes de confiar no saldo")
    if corrigidos or preenchidos:
        saldo = estimativa.get("saldo_disponivel")
        estimativa["cabe_na_sprint"] = saldo is not None and estimativa.get("total_pontos", 0) <= saldo
    if alertas:
        estimativa["alertas"] = [*(estimativa.get("alertas") or []), *alertas]
    estimativa["numeros_conferidos"] = calculo is not None and not corrigidos and not ausencia_ignorada
    return {"resultado": estimativa, "messages": [AIMessage(content=json.dumps(estimativa, ensure_ascii=False))]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, ferramentas_de(["calcular_capacidade_sprint", "consultar_backlog_sql", "consultar_feriados"]), Estimativa,
                                  pos_entrega=conferir_origem_dos_numeros)


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("Estimativa")
def _estimativa_demo(texto: str) -> dict:
    projeto = roteiro.extrair_projeto(texto) or "PagaFacil"
    pontos = [int(p) for p in re.findall(r'"pontos":\s*(\d+)', texto)]
    saldo = re.search(r'"saldo_disponivel":\s*(-?\d+)', texto)
    liquida = re.search(r'"capacidade_liquida":\s*(\d+)', texto)
    sprint = re.search(r'"sprint":\s*(\d+)', texto)
    total = sum(pontos[:5])
    cabe = bool(saldo) and total <= int(saldo.group(1))
    return {
        "projeto": projeto,
        "sprint_alvo": int(sprint.group(1)) if sprint else None,
        "total_pontos": total,
        "capacidade_liquida": int(liquida.group(1)) if liquida else None,
        "saldo_disponivel": int(saldo.group(1)) if saldo else None,
        "cabe_na_sprint": cabe,
        "recomendacao": "Cabe na sprint." if cabe else "Não cabe no saldo da sprint: registrar no backlog e planejar na próxima.",
        "alocacoes": [],
        "alertas": [] if cabe else ["Saldo insuficiente ou sprint planejada inexistente"],
    }
