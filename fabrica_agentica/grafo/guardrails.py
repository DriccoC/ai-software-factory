"""Guardrails preventivos da fábrica (F5.8), num só lugar.

Ferramentas permitidas por agente (lista de permissão): o grafo de um especialista não é construído se receber uma
ferramenta fora da lista dele. Assim, uma mudança de código que dê ao Revisor uma ferramenta de escrita, ou ao
Estimador acesso ao repositório, falha na construção, não em produção.

Os outros guardrails preventivos ficam onde agem, e esta tabela aponta para eles:
- SQL só de leitura: ferramentas/sql.py (SELECT/WITH, LIMIT forçado, conexão read-only).
- Sandbox sem rede: sandbox/executor.py (docker --network none na fase de execução).
- Escrita só no workspace da tarefa: ferramentas/repositorio.py (caminho resolvido dentro do workspace).
- Limite de rodadas de ferramentas por tarefa: agentes/base/especialista.py (limite_iteracoes).
- Limite de iterações Gerador -> qualidade e de delegações: agentes/tech_lead/supervisor.py.
- Orçamento de tokens e tempo por demanda: grafo/orcamento.py.
- Efeito colateral externo (push, PR, backlog) só com autorização humana (H2): agentes/entrega/agente.py.
"""

from __future__ import annotations

from typing import Iterable

LEITURA_WORKSPACE = {"ler_arquivo_workspace", "listar_arquivos_workspace", "diff_da_branch"}

FERRAMENTAS_PERMITIDAS: dict[str, set[str]] = {
    "requisitos": {"buscar_manual_engenharia", "decompor_demanda"},
    "arquiteto": {"buscar_manual_engenharia", "buscar_codigo_sandbox", "listar_arquivos_repositorio", "ler_arquivo_repositorio", "consultar_pypi",
                  "comparar_versoes", "consultar_vulnerabilidades"},
    "estimador": {"calcular_capacidade_sprint", "consultar_backlog_sql", "consultar_feriados"},
    "gerador": {"ler_arquivo_workspace", "listar_arquivos_workspace", "escrever_arquivo_workspace", "substituir_trecho_workspace",
                "buscar_codigo_sandbox"},
    "revisor": LEITURA_WORKSPACE | {"analisar_lint_workspace", "buscar_manual_engenharia"},
    "qa": LEITURA_WORKSPACE | {"escrever_teste_qa", "executar_testes_sandbox"},
    "seguranca": LEITURA_WORKSPACE - {"listar_arquivos_workspace"} | {"analisar_sast_workspace", "procurar_segredos_workspace",
                                                                       "verificar_dependencias_workspace", "classificar_cvss",
                                                                       "buscar_manual_engenharia"},
    "documentacao": LEITURA_WORKSPACE | {"escrever_documentacao_workspace"},
    "avaliador_auditor": {"diff_da_branch", "ler_arquivo_workspace", "buscar_manual_engenharia"},
    "entrega": set(),  # grafo determinístico: publica e registra pelo código, não por escolha de um modelo
}


class FerramentaNaoPermitida(PermissionError):
    pass


def conferir_ferramentas(agente: str, ferramentas: Iterable) -> None:
    permitidas = FERRAMENTAS_PERMITIDAS.get(agente)
    if permitidas is None:
        raise FerramentaNaoPermitida(f"Agente {agente!r} sem lista de ferramentas permitidas.")
    fora = sorted({f.name for f in ferramentas} - permitidas)
    if fora:
        raise FerramentaNaoPermitida(f"Ferramentas fora da lista de permissão de {agente!r}: {', '.join(fora)}")
