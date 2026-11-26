"""F3.3: a coordenação muda o resultado? Código do Gerador sozinho × depois do laço com o Revisor.

Cada demanda roda uma vez pela fábrica (supervisor + especialistas, transporte local). O commit da 1ª iteração
do Gerador é o que sairia SEM revisão; o commit final é o que sai COM o laço Gerador ↔ Revisor. Nos dois commits
medimos lint (ruff), testes (pytest no próprio serviço) e os bloqueantes apontados pelo Revisor.

    .venv/bin/python scripts/comparar_revisao.py        # Claude; saída em relatorio/etapa2/fase3_revisao.*
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("LANGSMITH_PROJECT", "ai-software-factory")

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from fabrica_agentica.a2a.transporte import TransporteLocal  # noqa: E402
from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica  # noqa: E402
from fabrica_agentica.config import provedor  # noqa: E402
from fabrica_agentica.ferramentas import repositorio as repo  # noqa: E402

SAIDA = RAIZ / "relatorio" / "etapa2"
DEMANDAS = [
    "Quero listar os pagamentos de um pagador específico no PagaFacil, com paginação.",
    "Precisamos de um endpoint de resumo no PagaFacil com o total pago e o total pendente, em centavos.",
    "Quero permitir o pagamento parcial de uma cobrança no PagaFacil, registrando o valor já pago.",
    "Precisamos que cobranças pendentes há mais de 30 dias possam ser marcadas como expiradas no PagaFacil.",
    "Quero registrar uma descrição de motivo ao cancelar uma cobrança no PagaFacil e consultá-la depois.",
]


def _rodar(comando: list[str], cwd: Path, timeout: int = 600) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in {"VIRTUAL_ENV"}}
    return subprocess.run(comando, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)


def medir(ws: Path, commit: str, pasta: str = "pagafacil") -> dict:
    """Lint e testes do serviço num commit (o workspace volta para a branch depois)."""
    branch = repo._git("rev-parse", "--abbrev-ref", "HEAD", cwd=ws).strip()
    repo._git("checkout", "-q", commit, cwd=ws)
    try:
        erros = repo.lint(ws, pasta)
        feito = _rodar(["uv", "run", "-q", "--python", "3.12", "--with-editable", ".[teste]", "pytest", "-q", "-p", "no:warnings", "-p", "no:cacheprovider"], ws / pasta)
        saida = feito.stdout + feito.stderr
        passou = int((re.search(r"(\d+) passed", saida) or [0, 0])[1])
        falhou = int((re.search(r"(\d+) failed", saida) or [0, 0])[1]) + int((re.search(r"(\d+) errors?", saida) or [0, 0])[1])
        return {"commit": commit, "lint_erros": len(erros), "lint_codigos": sorted({e["codigo"] for e in erros}),
                "testes_passaram": passou, "testes_falharam": falhou, "pytest_ok": feito.returncode == 0}
    finally:
        repo._git("checkout", "-q", "--", ".", cwd=ws)
        repo._git("clean", "-fdq", cwd=ws)
        repo._git("checkout", "-q", branch, cwd=ws)


def main() -> None:
    SAIDA.mkdir(parents=True, exist_ok=True)
    linhas = []
    destino = SAIDA / f"fase3_revisao_{provedor()}.json"
    for i, demanda in enumerate(DEMANDAS, 1):
        try:
            linhas.append(rodar_demanda(i, demanda))
        except Exception as erro:  # uma falha (ex.: crédito da API) não apaga as demandas já medidas
            linhas.append({"demanda": demanda, "erro": f"{type(erro).__name__}: {erro}"[:400], "revisoes": [], "aprovado_final": False})
            print(f"{i}. ERRO: {linhas[-1]['erro']}", flush=True)
        destino.write_text(json.dumps({"provedor": provedor(), "parcial": True, "demandas": linhas}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    resumir(linhas, destino)


def rodar_demanda(i: int, demanda: str) -> dict:
    if True:
        fabrica = Fabrica(transporte=TransporteLocal(checkpointer=InMemorySaver()), checkpointer=InMemorySaver())
        thread = f"cmp-revisao-{i}"
        inicio = time.perf_counter()
        r = fabrica.enviar(demanda, thread)
        escalonado = None
        if r.get("pendente") and r["pendente"].get("tipo") == "escalonamento":
            escalonado = "aceitar"
            r = fabrica.responder(thread, escalonado)
        estado = fabrica.estado(thread)
        revisoes = [v for v in estado.get("revisoes", []) if v.get("demanda_id") == estado.get("demanda_id")]
        linha = {"demanda": demanda, "demanda_id": estado.get("demanda_id"), "duracao_s": round(time.perf_counter() - inicio, 1),
                 "rotas": [x["decisao"] for x in r["rotas"]], "revisoes": revisoes, "escalonado": escalonado,
                 "aprovado_final": bool(revisoes and revisoes[-1].get("aprovado"))}
        if revisoes and revisoes[0].get("commit"):
            ws = repo.caminho_workspace(estado["demanda_id"])
            final = (r["quadro"].get("codigo") or {}).get("commit") or revisoes[-1]["commit"]
            linha["sem_revisor"] = medir(ws, revisoes[0]["commit"])
            linha["com_revisor"] = medir(ws, final) if final != revisoes[0]["commit"] else linha["sem_revisor"]
        s, c = linha.get("sem_revisor", {}), linha.get("com_revisor", {})
        print(f"{i}. {len(revisoes)} revisão(ões) aprovado={linha['aprovado_final']} {linha['duracao_s']}s | sem revisor: lint={s.get('lint_erros')} "
              f"testes={s.get('testes_passaram')}/{s.get('testes_falharam')} | com revisor: lint={c.get('lint_erros')} "
              f"testes={c.get('testes_passaram')}/{c.get('testes_falharam')}", flush=True)
        return linha


def resumir(linhas: list[dict], destino: Path) -> None:
    def soma(chave, campo):
        return sum((l.get(chave) or {}).get(campo, 0) for l in linhas)

    resumo = {
        "demandas": len(linhas),
        "aprovadas_ao_final": sum(l["aprovado_final"] for l in linhas),
        "media_revisoes": round(sum(len(l["revisoes"]) for l in linhas) / max(len(linhas), 1), 2),
        "com_erro": sum(1 for l in linhas if l.get("erro")),
        "bloqueantes_na_1a_revisao": sum((l["revisoes"][0].get("bloqueantes") or 0) for l in linhas if l["revisoes"]),
        "lint_sem_revisor": soma("sem_revisor", "lint_erros"), "lint_com_revisor": soma("com_revisor", "lint_erros"),
        "testes_falhando_sem_revisor": soma("sem_revisor", "testes_falharam"), "testes_falhando_com_revisor": soma("com_revisor", "testes_falharam"),
        "demandas_com_pytest_ok_sem_revisor": sum(bool((l.get("sem_revisor") or {}).get("pytest_ok")) for l in linhas),
        "demandas_com_pytest_ok_com_revisor": sum(bool((l.get("com_revisor") or {}).get("pytest_ok")) for l in linhas),
        "aprovacoes_corrigidas_pelo_lint": sum(bool(v.get("aprovacao_corrigida_pelo_lint")) for l in linhas for v in l["revisoes"]),
    }
    relatorio = {"provedor": provedor(), "gerado_em": time.strftime("%Y-%m-%d %H:%M"), "resumo": resumo, "demandas": linhas}
    destino.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
