"""Busca de chamados parecidos no backlog, para a triagem de duplicidade do supervisor.

Erro de produção corrigido na F6.8 (diagnosticado pelo tracing do LangSmith): a triagem procurava cada termo extraído
pelo LLM como UMA substring (`LIKE '%pagamento pix%'`, `'%fatura pix%'`), então a história 133 "Pagamento de fatura
por Pix" nunca aparecia, e uma duplicata conhecida virava um planejamento completo.

Agora a busca é por PALAVRA: as palavras do pedido e dos termos, sem as palavras vazias, com um radical simples (até
6 letras) e tolerante a acento (vogais e "c" viram o curinga `_` do LIKE). Uma só consulta traz as histórias que têm
qualquer uma das palavras, no projeto da demanda quando ele é conhecido, ordenadas pelo número de palavras em comum.
O LLM da triagem continua decidindo se é duplicata; a busca só precisa trazer os candidatos certos.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Optional

from fabrica_agentica.ferramentas.repositorio import PALAVRAS_VAZIAS

VAZIAS = PALAVRAS_VAZIAS | {
    "cliente", "clientes", "pessoa", "usuaria", "usuarios", "quero", "ter", "fazer", "permitir", "conseguir", "precisa", "propria", "proprio",
    "depois", "antes", "sobre", "cada", "todos", "todas", "entre", "pelo", "pela", "mais", "menos", "tambem", "ainda", "seja", "forma",
    "manter", "garantir", "melhorar", "criar", "novo", "nova", "nao", "sem", "por", "the", "ser", "estar", "esta", "este", "isso", "aqui",
    "mesmo", "mesma", "vezes", "duas", "dois", "tela", "funcionalidade", "possivel", "consiga", "conforme",
}
RADICAL = 6
LIMITE_PALAVRAS = 8


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()


def palavras_de_busca(texto: str, termos: Iterable[str] = (), limite: int = LIMITE_PALAVRAS) -> list[str]:
    """Palavras-chave (radicais) dos termos do LLM e do texto do pedido, nessa ordem, sem repetição."""
    vistas: list[str] = []
    for fonte in [*termos, texto]:
        for palavra in re.findall(r"[a-z0-9]+", _sem_acento(fonte or "")):
            if len(palavra) < 3 or palavra in VAZIAS:
                continue
            radical = palavra[:RADICAL]
            if radical not in vistas:
                vistas.append(radical)
    return vistas[:limite]


def padrao_like(radical: str) -> str:
    """Vogais (e 'c' fora da primeira letra, por causa do 'ç') viram '_', um caractere qualquer no LIKE:
    'idempo' casa com 'Idempotência', 'criaca' com 'criação' e 'exclus' com 'Exclusão'."""
    cabeca, resto = radical[:1], radical[1:]
    if cabeca in "aeiou":
        cabeca = "_"
    return f"%{cabeca}{re.sub(r'[aeiouc]', '_', resto)}%"


def consulta_duplicidade(palavras: list[str], projeto: Optional[str] = None, limite: int = 10) -> Optional[str]:
    """SELECT de leitura com os candidatos a duplicata (o texto só tem [a-z0-9_%], sem risco de injeção)."""
    seguras = [p for p in palavras if re.fullmatch(r"[a-z0-9]+", p)]
    if not seguras:
        return None
    casos = [f"lower(h.titulo) LIKE '{padrao_like(p)}'" for p in seguras]
    acertos = " + ".join(f"(CASE WHEN {c} THEN 1 ELSE 0 END)" for c in casos)
    filtro_projeto = ""
    if projeto and re.fullmatch(r"[A-Za-z0-9]+", projeto):
        filtro_projeto = f" AND lower(p.nome) = '{projeto.lower()}'"
    return (f"SELECT h.historia_id, h.titulo, h.status, p.nome AS projeto, {acertos} AS palavras_em_comum "
            f"FROM historias h JOIN projetos p USING (projeto_id) WHERE ({' OR '.join(casos)}){filtro_projeto} "
            f"ORDER BY palavras_em_comum DESC, h.historia_id LIMIT {int(limite)}")
