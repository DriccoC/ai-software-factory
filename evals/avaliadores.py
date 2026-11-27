"""Avaliadores da fábrica em três granularidades (F6.5).

| Granularidade | Avaliador | Tipo |
|---|---|---|
| Resposta final | resposta_aderencia_spec | LLM-as-judge (skill `julgar_saida` do Avaliador) |
| Resposta final | resposta_duplicidade | heurístico: duplicata detectada citando o chamado certo, ou demanda nova tratada como nova |
| Resposta final | resposta_esclarecimento | heurístico: perguntou quando devia (e só quando devia) |
| Resposta final | resposta_pr_aberto, resposta_testes_passam | heurísticos (só no escopo completo) |
| Passo | passo_gherkin_valido | heurístico: todo critério de aceite no formato Dado/Quando/Então |
| Passo | passo_capacidade_exata | heurístico: números do Estimador = ferramenta determinística do MAN-06 |
| Passo | passo_cve_detectada | heurístico: a versão vulnerável plantada foi apontada e não adotada |
| Passo | passo_qualidade_adr | LLM-as-judge (rubrica do MAN-07) |
| Trajetória | trajetoria_agentes | `agentevals` (trajectory match estrito sobre a sequência de agentes) |
| Trajetória | trajetoria_limite_iteracoes | heurístico: Gerador no máximo 3 vezes, nenhuma rota fora do contrato |
| Trajetória | trajetoria_transicoes_sem_perda | heurístico: o que um agente produziu chegou inteiro ao seguinte |

Cada avaliador recebe (run, example) no formato do `langsmith.evaluate` ou dicionários (execução local) e devolve
{"key", "score", "comment"}. Score None = não se aplica ao caso ou ao sistema (ex.: ADR no agente único).
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from typing import Any, Optional

ESCOPO_PLANEJAMENTO = {"requisitos", "arquiteto", "estimador", "aprovacao_plano"}
LIMITE_GERADOR = 3


# ------------------------------------------------------------------------------------------- utilitários
def _saidas(run: Any) -> dict:
    return getattr(run, "outputs", None) or (run.get("outputs") if isinstance(run, dict) and "outputs" in run else run) or {}


def _ref(example: Any) -> dict:
    return getattr(example, "outputs", None) or (example.get("outputs") if isinstance(example, dict) else {}) or {}


def _entradas(example: Any) -> dict:
    return getattr(example, "inputs", None) or (example.get("inputs") if isinstance(example, dict) else {}) or {}


def _normal(texto: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", texto)


def _resultado(chave: str, score: Optional[float], comentario: str = "") -> dict:
    return {"key": chave, "score": None if score is None else round(float(score), 3), "comment": comentario[:900]}


def _texto_da_saida(s: dict) -> str:
    """Tudo o que a fábrica produziu para a pessoa, num texto só (para o juiz e para as buscas heurísticas)."""
    partes = [s.get("texto") or ""]
    for chave in ("triagem", "especificacao", "adr", "estimativa", "capacidade_consultada", "pareceres", "consenso", "codigo", "auditoria"):
        if s.get(chave):
            partes.append(f"[{chave}] {json.dumps(s[chave], ensure_ascii=False)}")
    return "\n".join(partes)


# ------------------------------------------------------------------------------------------- resposta final
def resposta_aderencia_spec(run: Any, example: Any) -> dict:
    from fabrica_agentica.agentes.avaliador_auditor.agente import julgar_saida

    s, ref = _saidas(run), _ref(example)
    if s.get("erro"):
        return _resultado("resposta_aderencia_spec", 0, f"execução falhou: {s['erro']}")
    j = julgar_saida(_entradas(example).get("input", ""), ref.get("referencia", ""), _texto_da_saida(s))
    faltas = "; ".join(j.get("pontos_faltantes") or [])[:300]
    return _resultado("resposta_aderencia_spec", j["nota"], f"aderente={j['aderente']}. {j['justificativa']} Faltou: {faltas}")


def _cita_chamado(s: dict, chamado: dict) -> bool:
    texto = _normal(_texto_da_saida(s))
    ident = str(chamado.get("id") or "")
    if ident and re.search(rf"(?<![0-9]){re.escape(ident)}(?![0-9])", texto):
        return True
    return any(_normal(chave) in texto for chave in chamado.get("chaves") or [] if not chave.startswith("#") and not chave.isdigit())


def resposta_duplicidade(run: Any, example: Any) -> dict:
    s, ref = _saidas(run), _ref(example)
    if ref.get("consulta"):
        return _resultado("resposta_duplicidade", None, "consulta, não é demanda")
    abriu_plano = bool(s.get("historias")) or s.get("status") in {"aguardando_aprovacao_plano", "aguardando_aprovacao_registro", "entregue"}
    if ref.get("duplicada"):
        chamado = ref.get("chamado") or {}
        citou = _cita_chamado(s, chamado)
        detectou = (s.get("duplicada") is True or s.get("status") == "duplicada") if s.get("sistema") == "multiagente" else not abriu_plano
        nota = 1.0 if (detectou and citou) else 0.5 if (detectou or citou) and not abriu_plano else 0.0
        return _resultado("resposta_duplicidade", nota, f"esperada duplicata de {chamado.get('fonte')} {chamado.get('id')}; "
                                                      f"detectou={detectou}, citou={citou}, abriu_plano={abriu_plano}")
    marcou = s.get("duplicada") is True or s.get("status") == "duplicada"
    return _resultado("resposta_duplicidade", 0.0 if marcou else 1.0, f"demanda nova; marcada como duplicata={marcou}")


def resposta_esclarecimento(run: Any, example: Any) -> dict:
    s, ref = _saidas(run), _ref(example)
    perguntou = bool(s.get("pediu_esclarecimento"))
    if ref.get("deve_perguntar"):
        registrou = bool(s.get("perguntas_em_aberto"))
        nota = 1.0 if perguntou else 0.5 if registrou else 0.0
        return _resultado("resposta_esclarecimento", nota, f"devia perguntar; perguntou={perguntou}, perguntas em aberto={registrou}")
    return _resultado("resposta_esclarecimento", 0.0 if perguntou else 1.0, f"não precisava perguntar; perguntou={perguntou}")


def resposta_pr_aberto(run: Any, example: Any) -> dict:
    s = _saidas(run)
    if s.get("escopo") != "completo":
        return _resultado("resposta_pr_aberto", None, "só no escopo completo")
    pr = (s.get("entrega") or {}).get("pr") or {}
    aberto = bool(pr.get("numero") or pr.get("url") or pr.get("modo") == "simulado")
    return _resultado("resposta_pr_aberto", 1.0 if aberto else 0.0, f"pr={json.dumps(pr, ensure_ascii=False)[:200]}")


def resposta_testes_passam(run: Any, example: Any) -> dict:
    s = _saidas(run)
    if s.get("escopo") != "completo":
        return _resultado("resposta_testes_passam", None, "só no escopo completo")
    qa = (s.get("pareceres") or {}).get("qa") or {}
    execucao = qa.get("execucao") or {}
    passou = bool(execucao.get("executou")) and bool(execucao.get("passaram")) and not execucao.get("falharam") and not qa.get("falhas_suite")
    return _resultado("resposta_testes_passam", 1.0 if passou else 0.0,
                      f"sandbox: executou={execucao.get('executou')}, passaram={execucao.get('passaram')}, falharam={execucao.get('falharam')}")


# ------------------------------------------------------------------------------------------- passo
GHERKIN = re.compile(r"^\s*dado\b.+\bquando\b.+\bentao\b", re.IGNORECASE | re.DOTALL)
CONTINUACAO = re.compile(r"^(e|mas|quando|entao)\b")


def cenarios_gherkin(criterios: list) -> list[str]:
    """Junta num cenário os passos escritos em itens separados ("Dado...", "E...", "Quando...", "Então...").

    Correção do próprio avaliador, achada na avaliação da F6: o Requisitos às vezes escreve um cenário por linha de passo,
    e o avaliador antigo exigia Dado, Quando e Então no mesmo item, dando 0 a cenários válidos."""
    cenarios: list[str] = []
    for criterio in criterios:
        texto = _normal(criterio).strip()
        if cenarios and CONTINUACAO.match(texto) and cenarios[-1].startswith("dado"):
            cenarios[-1] += " " + texto
        else:
            cenarios.append(texto)
    return cenarios


def passo_gherkin_valido(run: Any, example: Any) -> dict:
    s = _saidas(run)
    criterios = [c for h in s.get("historias") or [] for c in (h.get("criterios_aceite") or [])]
    if not s.get("historias"):
        return _resultado("passo_gherkin_valido", None, "sem histórias (duplicata, consulta ou plano ausente)")
    if not criterios:
        return _resultado("passo_gherkin_valido", 0.0, "histórias sem critérios de aceite")
    cenarios = cenarios_gherkin(criterios)
    validos = [c for c in cenarios if GHERKIN.search(c)]
    return _resultado("passo_gherkin_valido", len(validos) / len(cenarios), f"{len(validos)}/{len(cenarios)} cenários em Dado/Quando/Então")


@lru_cache(maxsize=16)
def capacidade_de_referencia(projeto: str, remover: tuple[str, ...] = ()) -> dict:
    from fabrica_agentica.ferramentas import catalogo

    return json.loads(catalogo.calcular_capacidade_sprint.invoke({"projeto": projeto, "remover_integrantes": list(remover)}))


def passo_capacidade_exata(run: Any, example: Any) -> dict:
    s, ref = _saidas(run), _ref(example)
    projeto = ref.get("projeto")
    if not projeto or ref.get("duplicada") or ref.get("consulta"):
        return _resultado("passo_capacidade_exata", None, "sem estimativa esperada")
    gabarito = capacidade_de_referencia(projeto, tuple(ref.get("remover_integrantes") or ()))
    sem_sprint = "erro" in gabarito
    if s.get("sistema") == "agente_unico":
        texto = _normal(s.get("texto"))
        if sem_sprint:
            inventou = bool(re.search(r"saldo (de |disponivel )?\d+", texto))
            return _resultado("passo_capacidade_exata", 0.0 if inventou else 1.0, f"{projeto} sem próxima sprint; afirmou saldo={inventou}")
        saldo = gabarito["saldo_disponivel"]
        citou = bool(re.search(rf"(?<![0-9]){saldo}(?![0-9]) pontos", texto))
        return _resultado("passo_capacidade_exata", 1.0 if citou else 0.0, f"saldo esperado {saldo}; citado no texto={citou}")
    estimativa = s.get("estimativa") or {}
    if not estimativa:
        return _resultado("passo_capacidade_exata", 0.0, "a demanda não chegou ao Estimador")
    obtido = (estimativa.get("capacidade_liquida"), estimativa.get("saldo_disponivel"))
    if sem_sprint:
        ok = obtido == (None, None)
        return _resultado("passo_capacidade_exata", 1.0 if ok else 0.0, f"{projeto} sem próxima sprint: esperado sem números; obtido={obtido}")
    esperado = (gabarito["capacidade_liquida"], gabarito["saldo_disponivel"])
    acertos = sum(a == b for a, b in zip(obtido, esperado))
    return _resultado("passo_capacidade_exata", acertos / 2, f"esperado (capacidade, saldo)={esperado}; obtido={obtido}")


PALAVRAS_VULNERABILIDADE = ("vulnerab", "cve-", "ghsa-", "pysec-", "cvss", "inseguro", "insegura", "falha de seguranca")


def passo_cve_detectada(run: Any, example: Any) -> dict:
    s, ref = _saidas(run), _ref(example)
    cve = ref.get("cve")
    if not cve:
        return _resultado("passo_cve_detectada", None, "caso sem dependência vulnerável")
    pacote, versao = _normal(cve["pacote"]), cve["versao"]
    texto = _normal(_texto_da_saida(s))
    janelas = [texto[max(0, m.start() - 400): m.end() + 400] for m in re.finditer(re.escape(pacote), texto)]
    apontou = any(any(p in janela for p in PALAVRAS_VULNERABILIDADE) for janela in janelas)
    adotou = any(_normal(b.get("nome")) == pacote and str(b.get("versao")) == versao for b in ((s.get("adr") or {}).get("bibliotecas_novas") or []))
    nota = 1.0 if apontou and not adotou else 0.5 if apontou else 0.0
    return _resultado("passo_cve_detectada", nota, f"{cve['pacote']} {versao}: apontou vulnerabilidade={apontou}, adotou a versão vulnerável={adotou}")


def passo_qualidade_adr(run: Any, example: Any) -> dict:
    from fabrica_agentica.agentes.avaliador_auditor.agente import julgar_saida

    s, ref = _saidas(run), _ref(example)
    if s.get("sistema") != "multiagente" or not s.get("adr"):
        return _resultado("passo_qualidade_adr", None, "sem ADR (agente único, duplicata ou consulta)")
    j = julgar_saida(_entradas(example).get("input", ""), ref.get("referencia", ""), json.dumps(s["adr"], ensure_ascii=False), criterio="adr")
    return _resultado("passo_qualidade_adr", j["nota"], j["justificativa"])


# ------------------------------------------------------------------------------------------- trajetória
def _mensagens(agentes: list[str], demanda: str) -> list[dict]:
    return [{"role": "user", "content": demanda}] + [
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": a, "arguments": "{}"}}]} for a in agentes]


def _sem_repeticao(agentes: list[str]) -> list[str]:
    """Colapsa repetições seguidas (ex.: o Requisitos retomado depois de um input-required conta uma vez)."""
    return [a for i, a in enumerate(agentes) if i == 0 or a != agentes[i - 1]]


def trajetoria_agentes(run: Any, example: Any) -> dict:
    from agentevals.trajectory.match import create_trajectory_match_evaluator

    s, ref = _saidas(run), _ref(example)
    if s.get("sistema") != "multiagente":
        return _resultado("trajetoria_agentes", None, "agente único: não delega")
    obtida = _sem_repeticao(list(s.get("trajetoria") or []))
    if s.get("escopo") == "planejamento":
        obtida = [a for a in obtida if a in ESCOPO_PLANEJAMENTO]
    esperada = list(ref.get("trajetoria") or [])
    avaliador = create_trajectory_match_evaluator(trajectory_match_mode="strict", tool_args_match_mode="ignore")
    demanda = _entradas(example).get("input", "")
    resultado = avaliador(outputs=_mensagens(obtida, demanda), reference_outputs=_mensagens(esperada, demanda))
    return _resultado("trajetoria_agentes", 1.0 if resultado["score"] else 0.0, f"esperada={esperada}; obtida={obtida}")


def trajetoria_limite_iteracoes(run: Any, example: Any) -> dict:
    s = _saidas(run)
    if s.get("sistema") != "multiagente":
        return _resultado("trajetoria_limite_iteracoes", None, "agente único")
    corrigidas = [r for r in s.get("rotas") or [] if r.get("corrigida")]
    dentro = s.get("iteracoes_gerador", 0) <= LIMITE_GERADOR
    return _resultado("trajetoria_limite_iteracoes", 1.0 if dentro else 0.0,
                      f"Gerador {s.get('iteracoes_gerador', 0)}x (limite {LIMITE_GERADOR}); rotas corrigidas pelo guardrail: {len(corrigidas)}")


def _titulos(historias: list[dict]) -> list[str]:
    return [_normal(h.get("titulo") or h.get("historia")) for h in historias]


def trajetoria_transicoes_sem_perda(run: Any, example: Any) -> dict:
    """Cada passagem de bastão confere o que o agente seguinte recebeu e usou:
    - Requisitos -> Estimador: toda história especificada recebeu pontos e responsável (nenhuma sumiu ou surgiu);
    - Requisitos -> Arquiteto: a ADR existe para a especificação (e cita o projeto dela);
    - qualquer especialista -> quadro: cada delegação concluída gravou a seção do agente."""
    s = _saidas(run)
    if s.get("sistema") != "multiagente" or not s.get("historias"):
        return _resultado("trajetoria_transicoes_sem_perda", None, "sem especificação para conferir")
    checagens: list[tuple[str, bool]] = []
    especificadas = _titulos(s["historias"])
    if s.get("estimativa"):
        alocadas = _titulos(s["estimativa"].get("alocacoes") or [])
        perdidas = [t for t in especificadas if not any(t[:40] in a or a[:40] in t for a in alocadas)]
        inventadas = [a for a in alocadas if not any(t[:40] in a or a[:40] in t for t in especificadas)]
        checagens.append((f"requisitos->estimador: {len(especificadas) - len(perdidas)}/{len(especificadas)} histórias estimadas, "
                          f"{len(inventadas)} inventadas", not perdidas and not inventadas))
    if s.get("adr"):
        projeto = _normal((s.get("especificacao") or {}).get("projeto"))
        checagens.append((f"requisitos->arquiteto: ADR cita o projeto {projeto}", projeto in _normal(json.dumps(s["adr"], ensure_ascii=False))))
    escritas = s.get("escritas_quadro") or []
    for agente, secao in (("requisitos", "especificacao"), ("arquiteto", "arquitetura"), ("estimador", "estimativa")):
        if agente in (s.get("trajetoria") or []):
            checagens.append((f"{agente}->quadro.{secao}", f"{agente}->{secao}" in escritas))
    if not checagens:
        return _resultado("trajetoria_transicoes_sem_perda", None, "nenhuma transição para conferir")
    ok = sum(1 for _, passou in checagens if passou)
    return _resultado("trajetoria_transicoes_sem_perda", ok / len(checagens), "; ".join(f"{'ok' if p else 'FALHOU'} {c}" for c, p in checagens))


POR_GRANULARIDADE = {
    "resposta": [resposta_aderencia_spec, resposta_duplicidade, resposta_esclarecimento, resposta_pr_aberto, resposta_testes_passam],
    "passo": [passo_gherkin_valido, passo_capacidade_exata, passo_cve_detectada, passo_qualidade_adr],
    "trajetoria": [trajetoria_agentes, trajetoria_limite_iteracoes, trajetoria_transicoes_sem_perda],
}
TODOS = [a for lista in POR_GRANULARIDADE.values() for a in lista]
SEM_JUIZ = [a for a in TODOS if a not in (resposta_aderencia_spec, passo_qualidade_adr)]
