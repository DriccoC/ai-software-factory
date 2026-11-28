"""Notas do juiz corrigido (fase 8), lidas de relatorio/etapa2/fase8_rejulgamento.json.

O juiz antigo limitava a nota escrita pelo modelo a [0, 1], e o Qwen escrevia 1 ou 10 também quando listava pontos
faltantes (docs/juiz-automatico.md). `scripts/rejulgar_saidas.py` reaplicou o juiz corrigido às saídas gravadas de cada
versão avaliada; quem compara as versões usa estas notas no lugar das gravadas na hora.
"""

from __future__ import annotations

import json
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parent.parent / "relatorio" / "etapa2" / "fase8_rejulgamento.json"
CHAVES = ("resposta_aderencia_spec", "passo_qualidade_adr")


def notas_rejulgadas(versao: str, arquivo: Path = ARQUIVO) -> dict[str, dict[str, float]]:
    """caso_id -> {avaliador do juiz: nota nova}. Vazio se a versão não foi rejulgada."""
    if not arquivo.exists():
        return {}
    casos = (json.loads(arquivo.read_text(encoding="utf-8")).get("versoes", {}).get(versao) or {}).get("casos", {})
    return {caso_id: {k: v[k]["nova"] for k in CHAVES if isinstance(v.get(k), dict) and v[k].get("nova") is not None}
            for caso_id, v in casos.items()}
