"""Consenso ponderado do portão de qualidade (Revisor, QA e Segurança).

Duas camadas, para que a votação só decida o que é de fato julgamento:

1. Portões objetivos (não votáveis): erro de lint (MAN-02), teste da suíte do projeto falhando ou não executado,
   e veto da Segurança (segredo exposto, CVSS >= 7,0, SAST grave). Qualquer um deles -> "ajustar".
2. Votação ponderada dos pareceres: cada agente vota aprovar (+1) ou ajustar (-1), multiplicado pelo peso e pela
   confiança que ele declarou:

       placar = Σ peso × confiança × voto        pesos: QA 0,40 · Revisor 0,35 · Segurança 0,25

   placar >= +0,20 -> aprovar; placar <= -0,20 -> ajustar; entre os dois -> indeciso (sobe para o humano).
   Parecer ausente (agente falhou) também é indeciso: não se aprova com voto faltando.

Pesos: o QA traz evidência executada (testes rodaram), o Revisor traz julgamento qualitativo e a Segurança, além do
veto objetivo, vota sobre o que as ferramentas não pegam. A calibragem com dados é a F6.7.
"""

from __future__ import annotations

PESOS = {"qa": 0.40, "revisor": 0.35, "seguranca": 0.25}
LIMIAR = 0.20


def portoes_objetivos(pareceres: dict) -> list[str]:
    revisor, qa, seguranca = (pareceres.get(a) or {} for a in ("revisor", "qa", "seguranca"))
    falhas = []
    erros_lint = (revisor.get("lint") or {}).get("erros") or 0
    if erros_lint:
        falhas.append(f"lint: {erros_lint} erro(s) (MAN-02)")
    execucao = qa.get("execucao") or {}
    if qa and (not execucao.get("executou", False) or execucao.get("tempo_esgotado")):
        falhas.append("a suíte de testes não executou no sandbox")
    if qa.get("falhas_suite"):
        falhas.append(f"{len(qa['falhas_suite'])} teste(s) da suíte do projeto falhando")
    if seguranca.get("veto"):
        falhas.append(f"veto da Segurança: {seguranca.get('motivo_veto')}")
    return falhas


def normalizar_confianca(valor) -> float:
    """Confiança entre 0 e 1. Ausente ou ilegível vale 0,5; zero vale zero (não é "ausente"). Modelos locais às vezes
    respondem em porcentagem (o Qwen 2.5 14B deu 100,0 na execução real), então valores entre 1 e 100 são divididos por 100."""
    if valor is None:
        return 0.5
    try:
        confianca = float(valor)
    except (TypeError, ValueError):
        return 0.5
    if 1.0 < confianca <= 100.0:
        confianca /= 100.0
    return min(max(confianca, 0.0), 1.0)


def calcular_consenso(pareceres: dict, iteracao: int) -> dict:
    """`pareceres` só com os pareceres da iteração atual (agente -> parecer)."""
    votos = {}
    for agente, peso in PESOS.items():
        p = pareceres.get(agente)
        if not p:
            votos[agente] = {"presente": False, "peso": peso, "contribuicao": 0.0}
            continue
        confianca = normalizar_confianca(p.get("confianca"))
        voto = 1 if p.get("aprovado") else -1
        votos[agente] = {"presente": True, "aprovado": bool(p.get("aprovado")), "confianca": confianca, "peso": peso,
                         "contribuicao": round(peso * confianca * voto, 3)}
    placar = round(sum(v["contribuicao"] for v in votos.values()), 3)
    portoes = portoes_objetivos(pareceres)
    ausentes = [a for a, v in votos.items() if not v["presente"]]
    if portoes:
        decisao, motivo = "ajustar", "portões objetivos: " + "; ".join(portoes)
    elif ausentes:
        decisao, motivo = "indeciso", f"parecer ausente: {', '.join(ausentes)}"
    elif placar >= LIMIAR:
        decisao, motivo = "aprovar", f"placar {placar} >= {LIMIAR}"
    elif placar <= -LIMIAR:
        decisao, motivo = "ajustar", f"placar {placar} <= -{LIMIAR}"
    else:
        decisao, motivo = "indeciso", f"placar {placar} entre -{LIMIAR} e {LIMIAR}: divergência sem maioria clara"
    return {"decisao": decisao, "placar": placar, "votos": votos, "portoes_objetivos": portoes, "motivo": motivo,
            "iteracao": iteracao, "pesos": PESOS, "limiar": LIMIAR}
