"""Execução real de uma demanda com um modelo de verdade (ex.: Qwen local via Ollama), do pedido à entrega.

Serve de evidência para H1 e H2 (F5.1) e de insumo para a análise de riscos (F5.9). O sistema pausa nos pontos humanos
como sempre; quem responde é a pessoa que roda o script, pelas opções abaixo, e o registro leva o nome dela.

    LLM_PROVIDER=ollama FABRICA_FERRAMENTAS=mcp .venv/bin/python scripts/execucao_real.py \
        --responsavel "Nome de quem decide" [--h1 aprovar] [--h2 autorizar] [--escalonamento aceitar] [--orcamento ampliar]

Isolamento: o backlog é uma cópia em logs/execucao_real/<data>/ (o registro de histórias não altera dados/backlog.db),
o Store de longo prazo também, e o PR é simulado (push só no espelho local). O script força GITHUB_ESCRITA_REAL=0,
mesmo que o .env diga 1; só `--escrita-real` publica no GitHub (e abre issues de verdade).
Saídas: eventos.jsonl (streaming) e resultado.json na mesma pasta.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

DEMANDA = ("No PagaFacil, quero um endpoint para estornar uma cobrança paga, total ou parcialmente, registrando o motivo "
           "do estorno e impedindo estorno acima do valor pago.")
PERGUNTA_PADRAO = "Siga com a sua melhor suposição, registre a premissa no artefato e continue."


def isolar(pasta: Path) -> None:
    from fabrica_agentica import config
    from fabrica_agentica.agentes.entrega import agente as entrega
    from fabrica_agentica.ferramentas import acoes, apis, sql

    copia = pasta / "backlog.db"
    shutil.copy(config.CAMINHO_BANCO, copia)
    config.CAMINHO_BANCO = acoes.CAMINHO_BANCO = copia
    acoes.CAMINHO_MEMORIA = pasta / "memoria.db"
    apis.CAMINHO_LOGS = entrega.CAMINHO_LOGS = pasta
    original = sql.conexao_leitura
    sql.conexao_leitura = lambda caminho=copia: original(caminho)


def resposta_para(pendente: dict, args) -> object:
    tipo = pendente.get("tipo")
    if tipo == "aprovacao_plano":
        return {"decisao": args.h1, "responsavel": args.responsavel, "observacoes": "execução de verificação (script)"}
    if tipo == "autorizacao_entrega":
        return {"decisao": args.h2, "responsavel": args.responsavel, "motivo": "execução de verificação (script)"}
    if tipo == "escalonamento":
        return {"escolha": args.escalonamento}
    if tipo == "orcamento":
        return {"decisao": args.orcamento, "responsavel": args.responsavel}
    return PERGUNTA_PADRAO  # pergunta de especialista


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demanda", default=DEMANDA)
    parser.add_argument("--responsavel", required=True)
    parser.add_argument("--h1", default="aprovar", choices=["aprovar", "editar", "rejeitar"])
    parser.add_argument("--h2", default="autorizar", choices=["autorizar", "rejeitar"])
    parser.add_argument("--escalonamento", default="aceitar", choices=["aceitar", "mais_uma_iteracao", "encerrar"])
    parser.add_argument("--orcamento", default="ampliar", choices=["ampliar", "encerrar"])
    parser.add_argument("--max-pausas", type=int, default=12)
    parser.add_argument("--escrita-real", action="store_true", help="publica no GitHub do sandbox (push, PR e issues reais)")
    args = parser.parse_args()
    # antes de importar a fábrica: o load_dotenv não sobrescreve variável já definida
    os.environ["GITHUB_ESCRITA_REAL"] = "1" if args.escrita_real else "0"

    pasta = RAIZ / "logs" / "execucao_real" / datetime.now().strftime("%Y%m%d-%H%M%S")
    pasta.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("FABRICA_STORE", str(pasta / "store.db"))
    isolar(pasta)

    from langgraph.checkpoint.memory import InMemorySaver

    from fabrica_agentica.a2a.transporte import TransporteLocal
    from fabrica_agentica.agentes.tech_lead.fabrica import Fabrica
    from fabrica_agentica.config import provedor

    fabrica = Fabrica(transporte=TransporteLocal(checkpointer=InMemorySaver()), checkpointer=InMemorySaver())
    thread, inicio = "execucao-real", time.perf_counter()
    pausas: list[dict] = []
    mensagem, resposta, resultado = args.demanda, None, {}
    with open(pasta / "eventos.jsonl", "w", encoding="utf-8") as eventos:
        def registrar(origem: str, dado: dict) -> None:
            linha = {"t_s": round(time.perf_counter() - inicio, 1), "origem": origem, **dado}
            eventos.write(json.dumps(linha, ensure_ascii=False, default=str) + "\n")
            eventos.flush()
            if origem == "supervisor":
                print(f"[{linha['t_s']:>7}s] {dado.get('titulo')}: {str(dado.get('detalhe'))[:150]}", flush=True)

        for _ in range(args.max_pausas + 1):
            for origem, dado in fabrica.transmitir(thread, mensagem=mensagem, resposta=resposta):
                if origem == "fim":
                    resultado = dado
                else:
                    registrar(origem, dado)
            pendente = resultado.get("pendente")
            if not pendente:
                break
            mensagem, resposta = None, resposta_para(pendente, args)
            pausas.append({"tipo": pendente.get("tipo"), "resposta": resposta, "t_s": round(time.perf_counter() - inicio, 1),
                           "resumo": {k: pendente.get(k) for k in ("motivo", "auditoria", "pergunta", "agente", "estimativa") if pendente.get(k)}})
            registrar("pausa_humana", pausas[-1])
            print(f"[pausa] {pendente.get('tipo')} -> {resposta}", flush=True)

    relatorio = {"provedor": provedor(), "modelo": os.getenv("OLLAMA_MODEL", "qwen2.5:14b") if provedor() == "ollama" else None,
                 "ferramentas": os.getenv("FABRICA_FERRAMENTAS", "direto"), "demanda": args.demanda, "duracao_total_s": round(time.perf_counter() - inicio, 1),
                 "pausas_humanas": pausas, "rotas": resultado.get("rotas"), "saida": resultado.get("saida"), "resposta_final": resultado.get("resposta")}
    (pasta / "resultado.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\nstatus: {(resultado.get('saida') or {}).get('status')} · {relatorio['duracao_total_s']} s · evidência em {pasta.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
