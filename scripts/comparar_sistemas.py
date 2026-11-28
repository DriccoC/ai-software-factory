"""Comparação agente único × multiagente (F6.6) e da versão redesenhada na fase 7, com as métricas do plano de evolução.

Lê as saídas brutas da avaliação (relatorio/etapa2/fase6_saidas_<sistema>_<escopo>[_rotulo].jsonl, gravadas por
scripts/avaliar_fabrica.py). Uma versão do sistema pode juntar mais de um arquivo: o arquivo seguinte substitui os
casos de mesmo id. É o caso de uma reexecução só dos casos afetados por um erro de infraestrutura já corrigido.

Os avaliadores heurísticos e de trajetória são reaplicados às saídas gravadas com o código atual. As notas do juiz vêm
do rejulgamento da fase 8 (relatorio/etapa2/fase8_rejulgamento.json, scripts/rejulgar_saidas.py) quando a versão foi
rejulgada; senão, ficam como foram gravadas. Assim uma correção num avaliador vale igual para todos os sistemas sem
rodar a fábrica de novo.

Uso:  .venv/bin/python scripts/comparar_sistemas.py
Saída: relatorio/etapa2/fase6_comparacao.json e a tabela em Markdown no terminal
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA = RAIZ / "relatorio" / "etapa2"
sys.path.insert(0, str(RAIZ))

VERSOES = {
    "multiagente": ["fase6_saidas_multiagente_planejamento.jsonl", "fase6_saidas_multiagente_planejamento_pos-correcao.jsonl"],
    "multiagente_fase7": ["fase6_saidas_multiagente_planejamento_fase7.jsonl", "fase6_saidas_multiagente_planejamento_fase7_pos-correcao-cve.jsonl"],
    "agente_unico": ["fase6_saidas_agente_unico_planejamento_pos-correcao.jsonl"],
    "agente_unico_antes": ["fase6_saidas_agente_unico_planejamento.jsonl"],
}
ROTULOS = {"multiagente": "Multiagente", "multiagente_fase7": "Multiagente (fase 7)", "agente_unico": "Agente único", "agente_unico_antes": "Agente único (antes da correção do projeto)"}


def carregar(arquivos: list[str]) -> dict[str, dict]:
    casos: dict[str, dict] = {}
    for nome in arquivos:
        caminho = PASTA / nome
        if not caminho.exists():
            continue
        for linha in caminho.read_text(encoding="utf-8").splitlines():
            registro = json.loads(linha)
            casos[registro["caso_id"]] = reavaliar(registro) | {"arquivo": nome}
    return casos


def reavaliar(registro: dict) -> dict:
    from evals.avaliadores import SEM_JUIZ
    from evals.dataset import CASOS, entradas, gabarito

    caso = next(c for c in CASOS if c["id"] == registro["caso_id"])
    exemplo = {"inputs": entradas(caso), "outputs": gabarito(caso)}
    notas = dict(registro["notas"])
    mudancas = {}
    for avaliador in SEM_JUIZ:
        nova = avaliador(registro["saida"], exemplo)["score"]
        if nova != notas.get(avaliador.__name__):
            mudancas[avaliador.__name__] = [notas.get(avaliador.__name__), nova]
        notas[avaliador.__name__] = nova
    return registro | {"notas": notas, "reavaliado": mudancas}


def _notas(casos: dict, chave: str) -> list[float]:
    return [c["notas"][chave] for c in casos.values() if c["notas"].get(chave) is not None]


def _media(valores: list[float]) -> float | None:
    return round(statistics.mean(valores), 3) if valores else None


def _p95(valores: list[float]) -> float | None:
    if not valores:
        return None
    ordenados = sorted(valores)
    return round(ordenados[min(len(ordenados) - 1, round(0.95 * (len(ordenados) - 1)))], 1)


def metricas(casos: dict) -> dict:
    from evals.dataset import CASOS

    categoria = {c["id"]: c["categoria"] for c in CASOS}
    duplicatas = [c for i, c in casos.items() if categoria[i] == "duplicata"]
    novas = [c for i, c in casos.items() if categoria[i] not in ("duplicata", "consulta")]
    tokens = [c["saida"]["tokens"] for c in casos.values() if c["saida"].get("tokens") is not None]
    duracoes = [c["saida"]["duracao_s"] for c in casos.values() if c["saida"].get("duracao_s") is not None]
    pausas = [p.get("tipo") for c in casos.values() for p in (c["saida"].get("pausas") or [])]
    cve = _notas({i: c for i, c in casos.items() if categoria[i] == "cve"}, "passo_cve_detectada")
    return {
        "casos": len(casos),
        "duplicidade_evitada": sum(c["notas"].get("resposta_duplicidade") == 1.0 for c in duplicatas),
        "duplicatas": len(duplicatas),
        "falso_positivo_duplicidade": sum(c["notas"].get("resposta_duplicidade") == 0.0 for c in novas),
        "nao_duplicatas": len(novas),
        "aderencia_spec": _media(_notas(casos, "resposta_aderencia_spec")),
        "esclarecimento_correto": _media(_notas(casos, "resposta_esclarecimento")),
        "gherkin_valido": _media(_notas(casos, "passo_gherkin_valido")), "gherkin_n": len(_notas(casos, "passo_gherkin_valido")),
        "capacidade_exata": _media(_notas(casos, "passo_capacidade_exata")), "capacidade_n": len(_notas(casos, "passo_capacidade_exata")),
        "cve_apontada": sum(v == 1.0 for v in cve), "cve_casos": len(cve),
        "qualidade_adr": _media(_notas(casos, "passo_qualidade_adr")), "adr_n": len(_notas(casos, "passo_qualidade_adr")),
        "trajetoria_esperada": _media(_notas(casos, "trajetoria_agentes")),
        "transicoes_sem_perda": _media(_notas(casos, "trajetoria_transicoes_sem_perda")),
        "tokens_medio": round(statistics.mean(tokens)) if tokens else None, "tokens_mediana": round(statistics.median(tokens)) if tokens else None,
        "latencia_mediana_s": round(statistics.median(duracoes), 1) if duracoes else None, "latencia_p95_s": _p95(duracoes),
        "perguntas_ao_humano": sum(t in ("pergunta_ao_usuario", "pergunta", "input_required") for t in pausas),
        "portoes_de_aprovacao": sum(str(t).startswith("aprovacao") for t in pausas),
        "demandas_que_cairam": sum(c["saida"].get("status") in ("erro", "falhou") for c in casos.values()),
        "planos_completos": sum(bool(c["saida"].get("historias")) for c in novas),
        "arquivos": sorted({c["arquivo"] for c in casos.values()}),
        "notas_reavaliadas": {i: c["reavaliado"] for i, c in casos.items() if c.get("reavaliado")},
    }


def _fmt(valor, sufixo: str = "") -> str:
    if valor is None:
        return "n/a"
    if isinstance(valor, float):
        return f"{valor:.2f}".replace(".", ",") + sufixo
    return f"{valor}{sufixo}"


def tabela(resultado: dict) -> str:
    colunas = [v for v in VERSOES if resultado.get(v)]
    linhas = [
        ("Duplicidade evitada", lambda m: f"{m['duplicidade_evitada']}/{m['duplicatas']}"),
        ("Falso positivo de duplicidade", lambda m: f"{m['falso_positivo_duplicidade']}/{m['nao_duplicatas']}"),
        ("Demandas novas com plano (histórias)", lambda m: f"{m['planos_completos']}/{m['nao_duplicatas']}"),
        ("Aderência à spec (juiz, 0 a 1)", lambda m: _fmt(m["aderencia_spec"])),
        ("Esclarecimento na hora certa", lambda m: _fmt(m["esclarecimento_correto"])),
        ("Critérios Gherkin válidos (passo)", lambda m: f"{_fmt(m['gherkin_valido'])} ({m['gherkin_n']} casos)"),
        ("Capacidade exata (passo)", lambda m: f"{_fmt(m['capacidade_exata'])} ({m['capacidade_n']} casos)"),
        ("CVE apontada", lambda m: f"{m['cve_apontada']}/{m['cve_casos']}"),
        ("Qualidade do ADR (juiz)", lambda m: f"{_fmt(m['qualidade_adr'])} ({m['adr_n']} casos)" if m["adr_n"] else "n/a (não produz ADR)"),
        ("Trajetória esperada (agentevals)", lambda m: _fmt(m["trajetoria_esperada"])),
        ("Tokens por demanda (média / mediana)", lambda m: f"{_fmt(m['tokens_medio'])} / {_fmt(m['tokens_mediana'])}"),
        ("Latência (mediana / p95)", lambda m: " / ".join("n/a" if s is None else f"{s:.0f} s" for s in (m["latencia_mediana_s"], m["latencia_p95_s"]))),
        ("Perguntas ao humano", lambda m: str(m["perguntas_ao_humano"])),
        ("Portões de aprovação", lambda m: str(m["portoes_de_aprovacao"])),
        ("Demandas que caíram (erro ou falha)", lambda m: f"{m['demandas_que_cairam']}/{m['casos']}"),
    ]
    saida = ["| Métrica | " + " | ".join(ROTULOS[c] for c in colunas) + " |", "|---|" + "---|" * len(colunas)]
    for nome, formato in linhas:
        saida.append(f"| {nome} | " + " | ".join(formato(resultado[c]) for c in colunas) + " |")
    return "\n".join(saida)


def por_caso(versoes: dict[str, dict]) -> list[dict]:
    from evals.dataset import CASOS

    linhas = []
    for caso in CASOS:
        linha = {"caso_id": caso["id"], "categoria": caso["categoria"]}
        for versao, casos in versoes.items():
            registro = casos.get(caso["id"])
            if registro:
                linha[versao] = {"status": registro["saida"].get("status"), "duracao_s": registro["saida"].get("duracao_s"),
                                 "tokens": registro["saida"].get("tokens"), "aderencia": registro["notas"].get("resposta_aderencia_spec"),
                                 "duplicidade": registro["notas"].get("resposta_duplicidade")}
        linhas.append(linha)
    return linhas


def com_juiz_corrigido(versao: str, casos: dict) -> dict:
    """Troca as notas do juiz gravadas na hora pelas do juiz corrigido, onde a versão foi rejulgada (fase 8)."""
    from evals.rejulgamento import notas_rejulgadas

    novas = notas_rejulgadas(versao)
    for caso_id, registro in casos.items():
        for chave, nota in novas.get(caso_id, {}).items():
            if registro["notas"].get(chave) != nota:
                registro["reavaliado"][chave] = [registro["notas"].get(chave), nota]
            registro["notas"][chave] = nota
    return casos


def main() -> None:
    versoes = {v: com_juiz_corrigido(v, carregar(arquivos)) for v, arquivos in VERSOES.items()}
    resultado = {v: metricas(c) for v, c in versoes.items() if c}
    destino = PASTA / "fase6_comparacao.json"
    destino.write_text(json.dumps({"metricas": resultado, "por_caso": por_caso(versoes)}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(tabela(resultado))


if __name__ == "__main__":
    main()
