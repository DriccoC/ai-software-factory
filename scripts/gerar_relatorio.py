"""Gera o relatório técnico da etapa 2 em PDF (F8.2): figuras, tabelas a partir das medições e o PDF.

1. Figuras em SVG, desenhadas aqui a partir dos dados (sem matplotlib nem mermaid): o fluxo da versão 1, a hierarquia
   da versão 2 e a árvore dos traces do erro real 1 (de relatorio/etapa2/fase8_langsmith.json).
2. Tabelas preenchidas a partir das medições gravadas: granularidades (avaliadores reaplicados às saídas e juiz
   corrigido), agente único × multiagente (fase6_comparacao.json), rejulgamento e experimentos do LangSmith.
3. Capturas de tela opcionais: cada PNG em relatorio/etapa2/capturas/ entra na seção 5.4, com a legenda de
   capturas/legendas.json.
4. relatorio_final.md → HTML (pandoc, relatorio/estilo.css) → PDF (Google Chrome headless).

Uso:  .venv/bin/python scripts/gerar_relatorio.py        Saída: relatorio/adriano_carvalho_ai-agents_langgraph-multiagent.pdf
"""

from __future__ import annotations

import html
import json
from collections import Counter
import statistics
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
PASTA = RAIZ / "relatorio" / "etapa2"
FIGURAS = PASTA / "figuras"
CAPTURAS = PASTA / "capturas"
PDF = RAIZ / "relatorio" / "adriano_carvalho_ai-agents_langgraph-multiagent.pdf"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

AZUL, AZUL_CLARO, LARANJA, LARANJA_CLARO, CINZA = "#2d5b8a", "#eaf1f8", "#c26a00", "#fde8c8", "#555"


# ------------------------------------------------------------------------------------------- SVG
def _svg(largura: int, altura: int, corpo: list[str]) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{largura}" height="{altura}" viewBox="0 0 {largura} {altura}" '
            f'font-family="Helvetica Neue, Arial, sans-serif" font-size="12">'
            f'<defs><marker id="seta" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{CINZA}"/></marker></defs>' + "".join(corpo) + "</svg>")


def _caixa(x, y, w, h, texto, humano=False, destaque=False) -> str:
    fundo, borda = (LARANJA_CLARO, LARANJA) if humano else ((AZUL, AZUL) if destaque else (AZUL_CLARO, AZUL))
    cor_texto = "#fff" if destaque and not humano else "#1d1d1f"
    linhas = texto.split("\n")
    textos = "".join(f'<text x="{x + w / 2}" y="{y + h / 2 + (i - (len(linhas) - 1) / 2) * 14 + 4}" text-anchor="middle" fill="{cor_texto}">'
                     f'{html.escape(linha)}</text>' for i, linha in enumerate(linhas))
    if humano:
        pontos = f"{x + w / 2},{y} {x + w},{y + h / 2} {x + w / 2},{y + h} {x},{y + h / 2}"
        return f'<polygon points="{pontos}" fill="{fundo}" stroke="{borda}" stroke-width="1.5"/>' + textos
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fundo}" stroke="{borda}" stroke-width="1.5"/>' + textos


def _seta(x1, y1, x2, y2, rotulo="", tracejada=False) -> str:
    estilo = ' stroke-dasharray="5,4"' if tracejada else ""
    linha = f'<path d="M{x1},{y1} L{x2},{y2}" stroke="{CINZA}" stroke-width="1.4" fill="none" marker-end="url(#seta)"{estilo}/>'
    if rotulo and abs(y1 - y2) < 5:  # horizontal: rótulo centrado acima da seta
        linha += f'<text x="{(x1 + x2) / 2}" y="{y1 - 7}" text-anchor="middle" font-size="10.5" fill="{CINZA}">{html.escape(rotulo)}</text>'
    elif rotulo:
        linha += f'<text x="{(x1 + x2) / 2 + 6}" y="{(y1 + y2) / 2 - 4}" font-size="10.5" fill="{CINZA}">{html.escape(rotulo)}</text>'
    return linha


def figura_fluxo_v1() -> str:
    c = []
    n = {  # id: (x, y, w, h, texto, humano)
        "pedido": (330, 10, 120, 34, "Pedido", False),
        "router": (290, 70, 200, 44, "Agent Router\n(grafo de capacidades)", False),
        "consulta": (40, 140, 190, 44, "Tech Lead ReAct\n(consulta, etapa 1)", False),
        "triagem": (300, 140, 180, 44, "Triagem\n(duplicidade)", False),
        "dup": (575, 140, 170, 44, "Responde citando\no chamado existente", False),
        "req": (90, 215, 150, 40, "Requisitos", False),
        "arq": (315, 215, 150, 40, "Arquiteto", False),
        "est": (540, 215, 150, 40, "Estimador", False),
        "h1": (310, 278, 160, 56, "H1: plano", True),
        "ger": (315, 360, 150, 40, "Gerador", False),
        "rev": (90, 430, 150, 40, "Revisor (ruff)", False),
        "qa": (315, 430, 150, 40, "QA (sandbox)", False),
        "seg": (540, 430, 150, 40, "Segurança (veto)", False),
        "con": (290, 500, 200, 44, "Consenso ponderado\n(portões + votos)", False),
        "doc": (40, 580, 150, 40, "Documentação", False),
        "aud": (230, 580, 150, 40, "Auditor de fidelidade", False),
        "h2": (410, 572, 140, 56, "H2: entrega", True),
        "ent": (625, 580, 120, 40, "Entrega: PR\ne backlog", False),
    }
    for chave, (x, y, w, h, t, hum) in n.items():
        c.append(_caixa(x, y, w, h, t, humano=hum, destaque=chave in ("router",)))
    centro = lambda k: (n[k][0] + n[k][2] / 2, n[k][1] + n[k][3] / 2)  # noqa: E731
    base = lambda k: (centro(k)[0], n[k][1] + n[k][3])  # noqa: E731
    topo = lambda k: (centro(k)[0], n[k][1])  # noqa: E731
    dir_ = lambda k: (n[k][0] + n[k][2], centro(k)[1])  # noqa: E731
    esq = lambda k: (n[k][0], centro(k)[1])  # noqa: E731
    c += [_seta(*base("pedido"), *topo("router")), _seta(*base("router"), *topo("consulta"), "consulta"),
          _seta(*base("router"), *topo("triagem"), "demanda"), _seta(*dir_("triagem"), *esq("dup"), "duplicada"),
          _seta(*base("triagem"), *topo("req")), _seta(*dir_("req"), *esq("arq")), _seta(*dir_("arq"), *esq("est")),
          _seta(*base("est"), *dir_("h1")), _seta(*base("h1"), *topo("ger"), "aprovar / editar"),
          _seta(*base("ger"), *topo("rev")), _seta(*base("ger"), *topo("qa"), "fan-out"), _seta(*base("ger"), *topo("seg")),
          _seta(*base("rev"), *topo("con")), _seta(*base("qa"), *topo("con")), _seta(*base("seg"), *topo("con")),
          _seta(*base("con"), *topo("doc"), "aprovar"), _seta(*dir_("doc"), *esq("aud")), _seta(*dir_("aud"), *esq("h2")),
          _seta(*dir_("h2"), *esq("ent"), "autorizar")]
    x0, y0 = dir_("con")
    c.append(f'<path d="M{x0},{y0} L740,{y0} L740,380 L{n["ger"][0] + n["ger"][2]},380" stroke="{CINZA}" stroke-width="1.4" '
             f'fill="none" marker-end="url(#seta)" stroke-dasharray="5,4"/>'
             f'<text x="600" y="{y0 - 6}" font-size="10.5" fill="{CINZA}">ajustar (até 3×)</text>')
    return _svg(760, 640, c)


def figura_hierarquia_v2() -> str:
    c = [_caixa(250, 10, 260, 50, "Tech Lead (v2)\nAgent Router · triagem · H1 · H2 · orçamento", destaque=True)]
    filhos = [("Líder de\nPlanejamento", 20), ("Líder de\nEngenharia", 175), ("Documentação", 330), ("Avaliador /\nAuditor", 470), ("Entrega", 610)]
    for texto, x in filhos:
        c.append(_caixa(x, 110, 130, 44, texto))
        c.append(_seta(380, 60, x + 65, 110, ""))
    c.append(f'<text x="395" y="92" font-size="10.5" fill="{CINZA}">AgentTool</text>')
    netos = [("Requisitos", 0, 85), ("Arquiteto", 0, 85), ("Estimador", 0, 85), ("Gerador", 1, 240), ("Revisor", 1, 240), ("QA", 1, 240), ("Segurança", 1, 240)]
    xs = [5, 95, 185, 285, 375, 465, 555]
    for (texto, pai, xp), x in zip(netos, xs):
        c.append(_caixa(x, 210, 82, 34, texto))
        c.append(_seta(xp, 154, x + 41, 210))
    c.append(f'<text x="285" y="268" font-size="10.5" fill="{CINZA}">Revisor ‖ QA ‖ Segurança + consenso na célula de Engenharia</text>')
    c.append(f'<rect x="5" y="285" width="740" height="26" rx="6" fill="#fff" stroke="{CINZA}" stroke-dasharray="5,4"/>'
             f'<text x="375" y="302" text-anchor="middle" fill="{CINZA}">Watchdog em toda chamada AgentTool: prazo pelo p95, novas tentativas com mutação do prompt, '
             f'contingência e circuit breaker</text>')
    return _svg(750, 320, c)


def figura_traces() -> str:
    dados = json.loads((PASTA / "fase8_langsmith.json").read_text(encoding="utf-8"))["erro_1_traces"]
    painéis = [("antes", "Antes da correção: a triagem não acha a história 133 e a demanda é planejada de novo"),
               ("depois-sem-fila", "Depois da correção: uma busca por radical acha a história 133 e a demanda encerra como duplicata")]
    c, y = [], 10
    for chave, titulo in painéis:
        arvore = dados[chave]["arvore"]
        total = arvore["segundos"] or 1
        c.append(f'<text x="10" y="{y + 14}" font-weight="bold" fill="{AZUL}">{html.escape(titulo)}</text>'
                 f'<text x="10" y="{y + 30}" font-size="10.5" fill="{CINZA}">trace raiz {arvore["nome"]}, {total:.0f} s; '
                 f'tags: {html.escape(", ".join(arvore["tags"]) or "nenhuma (erro 3, corrigido depois)")}</text>')
        y += 42
        for filho in arvore.get("filhos", []):
            segundos = filho["segundos"] or 0
            ferramentas = Counter(n["nome"] for n in filho.get("filhos", []) if n["tipo"] == "tool")
            rotulo = filho["nome"] + (" [" + ", ".join(f"{q}× {nome}" for nome, q in sorted(ferramentas.items())) + "]" if ferramentas else "")
            largura = max(2, 360 * segundos / total)
            cor = LARANJA if filho["nome"] == "triagem" else AZUL
            c.append(f'<text x="10" y="{y + 12}" font-size="11">{html.escape(rotulo[:72])}</text>'
                     f'<rect x="400" y="{y + 2}" width="{largura:.1f}" height="12" fill="{cor}" opacity="0.85"/>'
                     f'<text x="{405 + largura:.1f}" y="{y + 12}" font-size="10.5" fill="{CINZA}">{segundos:.1f} s</text>')
            y += 18
        y += 14
    return _svg(820, y, c)


# ------------------------------------------------------------------------------------------- tabelas
def _f(valor, casas: int = 2) -> str:
    if valor is None:
        return "—"
    if isinstance(valor, (int, float)):
        return f"{valor:.{casas}f}".replace(".", ",")
    return str(valor)


def tabela_granularidades() -> str:
    from evals.avaliadores import POR_GRANULARIDADE
    from scripts.comparar_sistemas import VERSOES, carregar, com_juiz_corrigido

    versoes = {"multiagente": "Multiagente, fase 6", "multiagente_fase7": "Multiagente, fase 7", "agente_unico": "Agente único"}
    casos = {v: com_juiz_corrigido(v, carregar(VERSOES[v])) for v in versoes}
    linhas = ["| Granularidade | Avaliador | " + " | ".join(versoes.values()) + " |", "|---|---|" + "---|" * len(versoes)]
    for granularidade, avaliadores in POR_GRANULARIDADE.items():
        for avaliador in avaliadores:
            celulas = []
            for v in versoes:
                notas = [c["notas"].get(avaliador.__name__) for c in casos[v].values() if c["notas"].get(avaliador.__name__) is not None]
                celulas.append(f"{_f(statistics.mean(notas))} ({len(notas)})" if notas else "—")
            if any(x != "—" for x in celulas):
                linhas.append(f"| {granularidade} | `{avaliador.__name__}` | " + " | ".join(celulas) + " |")
    return "\n".join(linhas) + "\n\nMédia de 0 a 1 e, entre parênteses, o número de casos em que o avaliador se aplica. O juiz (aderência e ADR) já está corrigido (seção 3.4)."


def tabela_comparacao() -> str:
    m = json.loads((PASTA / "fase6_comparacao.json").read_text(encoding="utf-8"))["metricas"]
    colunas = [("multiagente", "Multiagente, fase 6"), ("multiagente_fase7", "Multiagente, fase 7"), ("agente_unico", "Agente único")]
    linhas_def = [
        ("Duplicidade evitada", lambda x: f"{x['duplicidade_evitada']}/{x['duplicatas']}"),
        ("Falso positivo de duplicidade", lambda x: f"{x['falso_positivo_duplicidade']}/{x['nao_duplicatas']}"),
        ("Demandas novas com plano", lambda x: f"{x['planos_completos']}/{x['nao_duplicatas']}"),
        ("Aderência (juiz corrigido)", lambda x: _f(x["aderencia_spec"])),
        ("Esclarecimento na hora certa", lambda x: _f(x["esclarecimento_correto"])),
        ("Capacidade exata", lambda x: _f(x["capacidade_exata"])),
        ("CVE apontada", lambda x: f"{x['cve_apontada']}/{x['cve_casos']}"),
        ("Qualidade do ADR (juiz corrigido)", lambda x: _f(x.get("qualidade_adr")) if x.get("adr_n") else "não produz"),
        ("Trajetória esperada", lambda x: _f(x.get("trajetoria_esperada")) if x.get("trajetoria_esperada") is not None else "não se aplica"),
        ("Tokens por demanda (média)", lambda x: f"{x['tokens_medio']:,}".replace(",", ".")),
        ("Latência mediana", lambda x: f"{x['latencia_mediana_s']:.0f} s"),
        ("Demandas que caíram", lambda x: str(x["demandas_que_cairam"])),
    ]
    linhas = ["| Métrica | " + " | ".join(r for _, r in colunas) + " |", "|---|" + "---|" * len(colunas)]
    for nome, f in linhas_def:
        linhas.append(f"| {nome} | " + " | ".join(f(m[k]) for k, _ in colunas) + " |")
    return "\n".join(linhas)


def tabela_rejulgamento() -> str:
    arquivo = PASTA / "fase8_rejulgamento.json"
    if not arquivo.exists():
        return "*(rejulgamento ainda não executado)*"
    dados = json.loads(arquivo.read_text(encoding="utf-8"))["versoes"]
    rotulos = {"multiagente": "Multiagente, fase 6", "multiagente_fase7": "Multiagente, fase 7", "agente_unico": "Agente único",
               "agente_unico_antes": "Agente único, antes do erro 7"}
    linhas = ["| Versão | Aderência: antes → depois | ADR: antes → depois | Julgamentos | Nota escrita 10 ou 100 | Nota escrita 1 com `aderente: false` | Notas intermediárias depois |",
              "|---|---|---|---|---|---|---|"]
    for versao, rotulo in rotulos.items():
        casos = (dados.get(versao) or {}).get("casos")
        if not casos:
            continue
        juizos = [v[k] for v in casos.values() for k in ("resposta_aderencia_spec", "passo_qualidade_adr") if isinstance(v.get(k), dict) and "modelo" in v[k]]
        media = lambda chave, campo: statistics.mean(v[chave][campo] for v in casos.values() if isinstance(v.get(chave), dict) and v[chave].get(campo) is not None)  # noqa: E731
        adr = [v for v in casos.values() if "passo_qualidade_adr" in v]
        adr_txt = f"{_f(media('passo_qualidade_adr', 'antiga'))} → {_f(media('passo_qualidade_adr', 'nova'))} ({len(adr)})" if adr else "não produz"
        linhas.append(f"| {rotulo} | {_f(media('resposta_aderencia_spec', 'antiga'))} → {_f(media('resposta_aderencia_spec', 'nova'))} ({len(casos)}) | {adr_txt} | "
                      f"{len(juizos)} | {sum(1 for j in juizos if (j.get('modelo') or 0) > 1)} | "
                      f"{sum(1 for j in juizos if j.get('modelo') == 1 and j.get('aderente') is False)} | {sum(1 for j in juizos if 0 < j['nova'] < 1)} |")
    return "\n".join(linhas) + ("\n\nCada julgamento é uma chamada ao juiz (aderência em todos os casos; ADR só no multiagente). "
                               "\"Nota escrita\" é o número que o modelo pôs no campo `nota`; antes da correção, tudo isso virava 1,0.")


def tabela_experimentos() -> str:
    dados = json.loads((PASTA / "fase8_langsmith.json").read_text(encoding="utf-8"))
    situacao = {"8c3c6341": "teste do encanamento", "bbf9a895": "1ª rodada, interrompida (traces do erro 1)", "1055fd22": "multiagente, fase 6",
                "84fb2b30": "agente único, antes do erro 7", "9acdc46d": "interrompido", "3305dc42": "agente único", "57a3f596": "multiagente, 6 casos refeitos",
                "7df2b970": "multiagente, fase 7", "95e5cab3": "fase 7, 2 casos de CVE refeitos"}
    linhas = [f"Dataset `{dados['dataset']['nome']}` ({dados['dataset']['exemplos']} exemplos), projeto de tracing "
              f"`{dados['projeto_tracing']['nome']}` e fila de anotação `{dados['fila_anotacao']['nome']}` "
              f"({len(dados['fila_anotacao']['casos'])} casos, {len(dados['fila_anotacao']['notas_humanas'])} notas humanas até agora). "
              "Médias gravadas no LangSmith na hora de cada rodada (o juiz ainda sem a correção da seção 3.4); os nomes completos e os "
              "links estão em `docs/registro-langsmith.md`:", "",
              "| Experimento (id) | Início | Runs | Aderência | Trajetória | Capacidade | O que é |", "|---|---|---|---|---|---|---|"]
    for e in dados["experimentos"]:
        sufixo = e["nome"].rsplit("-", 1)[-1]
        md = e["medias"]
        data = e["inicio"][5:10].split("-")
        linhas.append(f"| `{sufixo}` | {data[1]}/{data[0]} {e['inicio'][11:16]} | {e['runs']} | {_f(md.get('resposta_aderencia_spec'))} | "
                      f"{_f(md.get('trajetoria_agentes'))} | {_f(md.get('passo_capacidade_exata'))} | {situacao.get(sufixo, '')} |")
    return "\n".join(linhas)


def capturas() -> str:
    imagens = sorted(CAPTURAS.glob("*.png")) if CAPTURAS.exists() else []
    if not imagens:
        return ""
    legendas = json.loads((CAPTURAS / "legendas.json").read_text(encoding="utf-8")) if (CAPTURAS / "legendas.json").exists() else {}
    return "\n\n".join(f"![{legendas.get(img.name, img.stem)}](capturas/{img.name})" for img in imagens) + "\n"


# ------------------------------------------------------------------------------------------- montagem
def main() -> None:
    FIGURAS.mkdir(exist_ok=True)
    (FIGURAS / "fluxo_v1.svg").write_text(figura_fluxo_v1(), encoding="utf-8")
    (FIGURAS / "hierarquia_v2.svg").write_text(figura_hierarquia_v2(), encoding="utf-8")
    (FIGURAS / "traces_erro1.svg").write_text(figura_traces(), encoding="utf-8")
    texto = (PASTA / "relatorio.md").read_text(encoding="utf-8")
    for marcador, conteudo in [("TABELA_GRANULARIDADES", tabela_granularidades()), ("TABELA_COMPARACAO", tabela_comparacao()),
                               ("TABELA_REJULGAMENTO", tabela_rejulgamento()), ("TABELA_EXPERIMENTOS", tabela_experimentos()),
                               ("CAPTURAS", capturas())]:
        texto = texto.replace(f"<!-- {marcador} -->", conteudo)
    final = PASTA / "relatorio_final.md"
    final.write_text(texto, encoding="utf-8")
    html_saida = PASTA / "relatorio.html"
    subprocess.run(["pandoc", str(final), "-s", "--toc", "--toc-depth=2", "-M", "toc-title=Sumário", "-M", "lang=pt-BR",
                    "-c", "../estilo.css", f"--resource-path={PASTA}", "-o", str(html_saida)], check=True)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={PDF}",
                    f"file://{html_saida}"], check=True, capture_output=True)
    print(f"PDF gerado: {PDF} ({PDF.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
