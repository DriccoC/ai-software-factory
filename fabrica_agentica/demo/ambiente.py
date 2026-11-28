"""Ambiente isolado dos notebooks da etapa 2 (F8.1) e da demonstração sem chaves.

Chamado na primeira célula de cada notebook, antes de importar o resto da fábrica:

    from fabrica_agentica.demo.ambiente import preparar
    amb = preparar()                 # modo demonstração: sem chave, sem rede, sem Docker
    amb = preparar("ollama")         # o mesmo, com o Qwen local (exige o Ollama no ar)

O que ele garante:

- **Provedor:** "demo" por padrão (modelo roteirizado de `demo/modelo_demo.py`). O `.env` não decide o provedor dos
  notebooks: quem roda escolhe aqui, de forma explícita.
- **Dados isolados:** backlog, memórias, Store, checkpoints, logs e workspaces vão para uma pasta temporária. Nenhum
  arquivo de `dados/` é alterado, nem quando a demonstração autoriza uma entrega (que registra histórias no backlog).
- **Sandbox sem credenciais:** o espelho do repositório sandbox é criado da semente versionada
  (`dados/sandbox/fabrica-agentica-sandbox.bundle`, a main do sandbox). O sandbox no GitHub é privado.
- **Nada sai da máquina sem pedido:** escrita real no GitHub sempre desligada; tracing no LangSmith desligado, a menos
  que `rastrear=True` (e haja chave no `.env`).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

PROVEDORES = {"demo", "ollama", "anthropic", "openai"}


@dataclass
class Ambiente:
    provedor: str
    pasta: Path
    backlog: Path
    espelho: Path
    rastreio: bool
    variaveis: dict = field(default_factory=dict)

    def __repr__(self) -> str:
        return (f"Ambiente(provedor={self.provedor!r}, pasta={str(self.pasta)!r}, rastreio={self.rastreio}, "
                f"sandbox={self.variaveis.get('FABRICA_SANDBOX')!r}, ferramentas={self.variaveis.get('FABRICA_FERRAMENTAS')!r})")


def _trocar_padrao(funcao, valor) -> None:
    """Troca o valor padrão do último parâmetro (o caminho do banco), fixado quando a função foi definida."""
    padroes = list(funcao.__defaults__ or ())
    if padroes:
        padroes[-1] = valor
        funcao.__defaults__ = tuple(padroes)


def preparar(provedor: str = "demo", rastrear: bool = False, mcp: bool = False, docker: bool = False) -> Ambiente:
    """Configura o processo do notebook. Chame uma vez, antes de importar os módulos da fábrica.

    `mcp=True` liga os servidores MCP (subprocessos stdio); `docker=True` usa o sandbox Docker sem rede nos testes do QA.
    No modo demonstração, o padrão é o catálogo local de ferramentas e o sandbox em processo local.
    """
    provedor = provedor.strip().lower()
    if provedor not in PROVEDORES:
        raise ValueError(f"provedor desconhecido: {provedor} (use um de {sorted(PROVEDORES)})")
    pasta = Path(tempfile.mkdtemp(prefix="fabrica-notebook-"))
    variaveis = {
        "LLM_PROVIDER": provedor,
        "LANGSMITH_TRACING": "true" if rastrear else "false",
        "GITHUB_ESCRITA_REAL": "0",
        "FABRICA_TRANSPORTE": "local",
        "FABRICA_FERRAMENTAS": "mcp" if mcp else "direto",
        "FABRICA_SANDBOX": "docker" if docker else "local",
        "FABRICA_WORKSPACES": str(pasta / "workspaces"),
        "FABRICA_SANDBOX_ESPELHO": str(pasta / "workspaces" / "_origem" / "fabrica-agentica-sandbox.git"),
        "FABRICA_STORE": str(pasta / "store.db"),
    }
    if provedor == "demo":
        variaveis |= {"APIS_OFFLINE": "1", "RAG_BACKEND": "faiss", "FABRICA_WATCHDOG_BACKOFF_S": "0"}
    os.environ.update(variaveis)

    # só agora a configuração é importada: o .env (load_dotenv) não sobrescreve o que foi definido acima
    from fabrica_agentica import config
    from fabrica_agentica.a2a import transporte
    from fabrica_agentica.agentes import langgraph_agente
    from fabrica_agentica.agentes.entrega import agente as entrega
    from fabrica_agentica.agentes.tech_lead import fabrica, grafo
    from fabrica_agentica.ferramentas import acoes, apis, repositorio, sql
    from fabrica_agentica.memoria import historico, longo_prazo
    from fabrica_agentica.observabilidade import callbacks

    backlog = pasta / "backlog.db"
    shutil.copy(config.CAMINHO_BANCO, backlog)
    (pasta / "logs").mkdir()
    config.CAMINHO_BANCO = acoes.CAMINHO_BANCO = sql.CAMINHO_BANCO = backlog
    _trocar_padrao(sql.conexao_leitura, backlog)
    _trocar_padrao(sql.executar_consulta, backlog)
    config.CAMINHO_MEMORIA = acoes.CAMINHO_MEMORIA = pasta / "memoria.db"
    _trocar_padrao(longo_prazo.MemoriaLongoPrazo.__init__, pasta / "memoria.db")
    _trocar_padrao(historico.HistoricoSQLite.__init__, pasta / "historico_conversas.db")
    config.CAMINHO_LOGS = apis.CAMINHO_LOGS = entrega.CAMINHO_LOGS = callbacks.CAMINHO_LOGS = pasta / "logs"
    grafo.CAMINHO_CHECKPOINTS = pasta / "checkpoints_tech_lead.db"
    fabrica.CAMINHO_CHECKPOINTS_FABRICA = pasta / "checkpoints_fabrica.db"
    transporte.CAMINHO_CHECKPOINTS_AGENTES = pasta / "checkpoints_agentes.db"
    langgraph_agente.CAMINHO_CHECKPOINTS = pasta / "checkpoints.db"

    repositorio.RAIZ_WORKSPACES = pasta / "workspaces"
    espelho = repositorio.criar_espelho_da_semente()
    return Ambiente(provedor=provedor, pasta=pasta, backlog=backlog, espelho=espelho,
                    rastreio=rastrear and bool(os.getenv("LANGSMITH_API_KEY")), variaveis=variaveis)


def desenhar(grafo, titulo: str = "") -> str:
    """Arestas de um grafo compilado em texto (o `draw_ascii` do LangGraph exige o pacote grandalf, e o
    `draw_mermaid_png` chama um serviço externo). Aresta condicional aparece tracejada (`-.->`)."""
    g = grafo.get_graph()
    linhas = [titulo] if titulo else []
    for aresta in sorted(g.edges, key=lambda a: (a.source != "__start__", a.source, a.target)):
        seta = "-.->" if aresta.conditional else "--->"
        linhas.append(f"  {aresta.source:<28} {seta} {aresta.target}")
    return "\n".join(linhas)
