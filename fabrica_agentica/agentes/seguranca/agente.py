"""Agente Segurança: dependências vulneráveis, falhas de código (SAST) e segredos expostos.

Depois da entrega do modelo, `conferir_seguranca` roda as três verificações de forma determinística. Segredo
exposto, dependência com CVSS >= 7,0 (regra do MAN-04) ou achado do bandit de severidade e confiança altas
viram VETO: no consenso, o veto da Segurança reprova a entrega, qualquer que seja o placar.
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
from fabrica_agentica.ferramentas import repositorio as repo
from fabrica_agentica.ferramentas.catalogo import classificar_cvss
from fabrica_agentica.ferramentas.qualidade import FERRAMENTAS_SEGURANCA
from fabrica_agentica.mcp_servidores.cliente import ferramentas_de
from fabrica_agentica.observabilidade.rastreio import para_servidor

CARTAO = CartaoAgente(
    nome="seguranca",
    titulo="Segurança",
    descricao="Procura dependências vulneráveis (OSV, CVSS e MAN-04), falhas de código (SAST com bandit) e segredos expostos na branch. Tem poder de veto no consenso.",
    skills=[Skill(id="auditar_seguranca", nome="Auditar segurança", descricao="Dependências, SAST e segredos, com veto para CVSS >= 7,0 ou segredo exposto")],
    secao_quadro="pareceres.seguranca",
    papel_modelo="auxiliar",
)

SISTEMA = """Você é o agente Segurança da AI Software Factory (NovaForja Software, empresa fictícia).
Audite a branch da demanda:
1. verificar_dependencias_workspace: dependências declaradas contra a base OSV; CVSS >= 7,0 bloqueia (MAN-04, use
   classificar_cvss para a faixa);
2. analisar_sast_workspace: falhas de código apontadas pelo bandit (injeção, desserialização insegura, criptografia fraca);
3. procurar_segredos_workspace: chaves, tokens ou senhas no código;
4. leia o diff (diff_da_branch) atrás de problemas que as ferramentas não pegam: autenticação ausente em rota sensível,
   dado pessoal em log (MAN-02), validação de entrada, autorização.
Consulte o manual (MAN-04 e MAN-05) quando precisar citar a regra. Para cada achado, dê severidade e correção.
Você não altera o código."""


class AchadoSeguranca(BaseModel):
    tipo: Literal["dependencia", "codigo", "segredo", "configuracao"]
    severidade: Literal["critica", "alta", "media", "baixa"]
    arquivo: str
    descricao: str
    correcao: str


class ParecerSeguranca(BaseModel):
    aprovado: bool
    resumo: str
    achados: list[AchadoSeguranca]
    maior_cvss: float = Field(default=0.0, description="Maior CVSS entre as dependências verificadas")
    confianca: float = Field(description="Confiança no parecer, de 0 a 1")


def conferir_seguranca(estado: EstadoEspecialista) -> dict:
    tarefa = estado.get("tarefa") or {}
    parecer = dict(estado.get("resultado") or {})
    ws = repo.caminho_workspace(tarefa.get("demanda_id", ""))
    pasta = repo.pasta_da_tarefa(tarefa)
    sast, segredos, deps = ([], [], [])
    verificou = bool(pasta and (ws / ".git").exists())
    if verificou:
        sast, segredos, deps = qualidade.sast(ws, pasta), qualidade.segredos(ws), qualidade.dependencias_vulneraveis(ws, pasta)
    achados = list(parecer.get("achados") or [])
    if not verificou:  # falha fechada: sem as verificações determinísticas, a Segurança não aprova
        achados.append({"tipo": "configuracao", "severidade": "alta", "arquivo": "-", "descricao": "Verificações determinísticas não executadas "
                        "(projeto ou workspace não localizado).", "correcao": "Conferir o contrato da tarefa (demanda e código)."})
    for s in segredos:
        achados.append({"tipo": "segredo", "severidade": "critica", "arquivo": s["arquivo"], "descricao": f"Possível {s['tipo']} no código.",
                        "correcao": "Remover do código e ler de variável de ambiente (MAN-02 §1)."})
    for b in sast:
        severidade = {"HIGH": "alta", "MEDIUM": "media"}.get(b["severidade_bandit"], "baixa")
        achados.append({"tipo": "codigo", "severidade": severidade, "arquivo": b["arquivo"], "descricao": f"{b['regra']}: {b['descricao']}",
                        "correcao": "Corrigir conforme a recomendação do bandit."})
    maior_cvss = max([float(parecer.get("maior_cvss") or 0)] + [float(d.get("maior_cvss") or 0) for d in deps])
    for d in deps:
        if (d.get("maior_cvss") or 0) >= 7.0:
            achados.append({"tipo": "dependencia", "severidade": "alta", "arquivo": f"{pasta}/pyproject.toml",
                            "descricao": f"{d['dependencia']}: {d['vulnerabilidades']} vulnerabilidade(s), CVSS máximo {d['maior_cvss']}.",
                            "correcao": "Subir a versão mínima para uma sem vulnerabilidade de CVSS >= 7,0 (MAN-04)."})
    sast_grave = [b for b in sast if b["severidade_bandit"] == "HIGH" and b["confianca_bandit"] == "HIGH"]
    motivos = ([f"{len(segredos)} segredo(s) exposto(s)"] if segredos else []) + ([f"CVSS {maior_cvss} >= 7,0"] if maior_cvss >= 7.0 else []) \
        + ([f"{len(sast_grave)} achado(s) do bandit de severidade e confiança altas"] if sast_grave else [])
    parecer.update({
        "achados": achados,
        "maior_cvss": maior_cvss,
        "veto": bool(motivos),
        "motivo_veto": "; ".join(motivos),
        "aprovado": bool(parecer.get("aprovado")) and not motivos and verificou,
        "verificacoes_executadas": verificou,
        "verificacoes": {"sast": len(sast), "segredos": len(segredos), "dependencias": deps},
        "iteracao": (tarefa.get("entradas") or {}).get("iteracao"),
    })
    return {"resultado": parecer, "messages": [AIMessage(content=json.dumps(parecer, ensure_ascii=False))]}


def construir():
    return construir_especialista(CARTAO, SISTEMA, [*FERRAMENTAS_SEGURANCA, classificar_cvss, *ferramentas_de(["buscar_manual_engenharia"])], ParecerSeguranca,
                                  pos_entrega=conferir_seguranca)


grafo = para_servidor(construir().compile(), CARTAO.nome)  # tags do agente nos traces do Agent Server (F6.3)


# ------------------------------------------------------------------- modo demonstração (sem chave)
@roteiro.registrar_estruturador("ParecerSeguranca")
def _parecer_seguranca_demo(texto: str) -> dict:
    return {"aprovado": True, "resumo": "[modo demonstração] As verificações determinísticas decidem.", "achados": [], "maior_cvss": 0.0, "confianca": 0.8}
