"""Agente QA / Testes: escreve testes para os critérios de aceite e executa a suíte no sandbox isolado.

Os testes extras do QA ficam numa pasta privada, fora da branch: o Gerador continua sendo o único que escreve
código na branch. Depois da entrega do modelo, `executar_e_conferir` roda os testes de novo, de forma
determinística. Falha na suíte do próprio projeto é fato objetivo (portão do consenso); falha só nos testes extras
do QA entra como voto do QA, com a causa provável que ele apontou.
"""

from __future__ import annotations

import json
from typing import Literal

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field

from fabrica_agentica.agentes.base.cartao import CartaoAgente, Skill
from fabrica_agentica.agentes.base.contrato import EstadoEspecialista
from fabrica_agentica.agentes.base.especialista import construir_especialista
from fabrica_agentica.demo import roteiro
from fabrica_agentica.ferramentas import qualidade
from fabrica_agentica.ferramentas.qualidade import FERRAMENTAS_QA
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="qa",
    titulo="QA / Testes",
    descricao="Escreve testes para os critérios de aceite sem cobertura e executa a suíte do serviço num sandbox Docker sem rede, apontando a causa provável de cada falha.",
    skills=[
        Skill(id="gerar_testes", nome="Gerar testes", descricao="Testes para critérios de aceite sem cobertura (pasta privada do QA)"),
        Skill(id="executar_testes", nome="Executar testes", descricao="Suíte do serviço + testes do QA no sandbox isolado"),
    ],
    secao_quadro="pareceres.qa",
)

SISTEMA = """Você é o agente QA da AI Software Factory (NovaForja Software, empresa fictícia).
Verifique se o código da branch cumpre os critérios de aceite da especificação, executando testes de verdade.

Como trabalhar:
1. Leia o diff (diff_da_branch) e os testes existentes do serviço (ler_arquivo_workspace).
2. Para cada critério de aceite sem teste, escreva um teste com escrever_teste_qa (arquivo test_qa_<assunto>.py na sua
   pasta privada; importe o serviço como `from app.main import app` e use o TestClient do FastAPI). Use dados de
   teste construídos por fábrica (MAN-02).
3. Rode executar_testes_sandbox e analise cada falha: é defeito no código, teste incorreto ou ambiente?
4. Se um teste seu estiver errado, corrija o teste e rode de novo antes de entregar.
Aprove só se a suíte passar e os critérios estiverem cobertos. Você não altera o código da branch."""


class FalhaTeste(BaseModel):
    teste: str
    provavel_causa: Literal["defeito_no_codigo", "teste_incorreto", "ambiente"]
    descricao: str


class ParecerQA(BaseModel):
    aprovado: bool
    resumo: str
    criterios_cobertos: list[str]
    criterios_descobertos: list[str] = Field(description="Critérios de aceite sem teste ou com teste falhando")
    testes_escritos: list[str] = Field(description="Arquivos de teste que o QA escreveu")
    falhas: list[FalhaTeste]
    confianca: float = Field(description="Confiança no parecer, de 0 a 1")


def executar_e_conferir(estado: EstadoEspecialista) -> dict:
    """Execução determinística depois do parecer do modelo: o resultado dos testes entra como fato."""
    tarefa = estado.get("tarefa") or {}
    parecer = dict(estado.get("resultado") or {})
    execucao = qualidade.rodar_testes(tarefa)
    falhas_suite = [f for f in execucao["falhas"] if f["teste"].startswith("tests/")]
    falhas_qa = [f for f in execucao["falhas"] if not f["teste"].startswith("tests/")]
    pasta = qualidade.pasta_qa(tarefa.get("demanda_id", ""))
    testes_qa = {p.name: p.read_text(encoding="utf-8")[:6000] for p in sorted(pasta.glob("test_*.py"))} if pasta.exists() else {}
    aprovado_pelo_modelo = bool(parecer.get("aprovado"))
    objetivo_ok = execucao["executou"] and not execucao["tempo_esgotado"] and not falhas_suite
    parecer.update({
        "aprovado": aprovado_pelo_modelo and objetivo_ok and not falhas_qa,
        "aprovacao_corrigida_pela_execucao": aprovado_pelo_modelo and not (objetivo_ok and not falhas_qa),
        "execucao": {k: execucao[k] for k in ("executou", "passaram", "falharam", "tempo_esgotado", "isolamento")},
        "falhas_suite": falhas_suite,
        "falhas_testes_qa": falhas_qa,
        "testes_qa": testes_qa,
        "iteracao": (tarefa.get("entradas") or {}).get("iteracao"),
    })
    return {"resultado": parecer, "messages": [AIMessage(content=json.dumps(parecer, ensure_ascii=False))]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, FERRAMENTAS_QA, ParecerQA, pos_entrega=executar_e_conferir)


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("ParecerQA")
def _parecer_qa_demo(texto: str) -> dict:
    return {"aprovado": True, "resumo": "[modo demonstração] A execução no sandbox decide.", "criterios_cobertos": [], "criterios_descobertos": [],
            "testes_escritos": [], "falhas": [], "confianca": 0.9}
