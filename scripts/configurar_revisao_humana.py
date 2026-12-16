"""Configura a rubrica da fila de anotação `fabrica-revisao-humana` no LangSmith (fase 8, pendência 7).

A fila foi criada na F6.5 só com a descrição; sem rubrica, o painel de revisão não mostra onde dar a nota. Este script:

1. cria as chaves de feedback `aderencia_humana` e `trajetoria_humana` (contínuas, de 0 a 1), se ainda não existirem;
2. grava na fila as instruções e os dois itens da rubrica, obrigatórios, com o critério de 0, 0,5 e 1.

É idempotente: rodar de novo só reescreve a rubrica. As chaves e a escala são as que `scripts/calibrar_juiz.py` lê.

Uso:  .venv/bin/python scripts/configurar_revisao_humana.py
"""

from __future__ import annotations

from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FILA = "fabrica-revisao-humana"

INSTRUCOES = (
    "Para cada caso, leia a demanda (entrada) e o que a fábrica produziu (saída: status, histórias, ADR, estimativa e "
    "trajetória). Em 'View item' > Details está a resposta de referência do dataset (campo 'referencia'). Dê as duas "
    "notas de 0 a 1 (vale 0,25 e 0,75), comente o motivo e clique em 'Next'. Dê a nota sem olhar a do juiz automático: "
    "a calibração compara as duas."
)

RUBRICA = {
    "aderencia_humana": {
        "descricao": "O plano resolve a demanda?",
        "notas": {
            "0": "Não resolve, contradiz a referência ou erra o essencial (por exemplo, replaneja algo que já existe).",
            "0.5": "Resolve em parte: falta um ponto essencial da referência ou há um erro menor.",
            "1": "Cumpre os pontos essenciais da referência, sem erro factual; numa duplicata, parou citando o chamado certo.",
        },
    },
    "trajetoria_humana": {
        "descricao": "Os agentes certos, na ordem certa?",
        "notas": {
            "0": "Caminho errado: tratou demanda como consulta, ou planejou uma duplicata.",
            "0.5": "Chegou ao fim com desvio (agente a mais, repetição).",
            "1": "Demanda nova: Requisitos, Arquiteto, Estimador e aprovação; duplicata: só a triagem, nenhum especialista.",
        },
    },
}


def main() -> None:
    from dotenv import load_dotenv
    from langsmith import Client

    load_dotenv(RAIZ / ".env")
    client = Client()

    existentes = {c.feedback_key for c in client.list_feedback_configs(feedback_key=list(RUBRICA))}
    for chave in RUBRICA:
        if chave in existentes:
            print(f"chave {chave}: já existe")
        else:
            client.create_feedback_config(chave, feedback_config={"type": "continuous", "min": 0.0, "max": 1.0})
            print(f"chave {chave}: criada (contínua, 0 a 1)")

    fila = next(iter(client.list_annotation_queues(name=FILA)), None)
    if fila is None:
        raise SystemExit(f"A fila {FILA} não existe; crie-a com scripts/avaliar_fabrica.py --fila-anotacao 5.")
    client.update_annotation_queue(
        fila.id,
        rubric_instructions=INSTRUCOES,
        rubric_items=[{"feedback_key": chave, "description": item["descricao"], "score_descriptions": item["notas"],
                       "is_required": True} for chave, item in RUBRICA.items()],
    )
    print(f"fila {FILA}: rubrica gravada com {len(RUBRICA)} itens")


if __name__ == "__main__":
    main()
