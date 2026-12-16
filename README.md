# AI Software Factory — fábrica de software multiagente com LangGraph

Projeto da disciplina **Arquiteturas Multiagentes com LangGraph** (MBA em Engenharia de IA, Infnet) · Adriano Carvalho

O Tech Lead Agêntico da disciplina anterior (um agente único que planejava demandas) virou o **supervisor de uma fábrica
de software com 13 agentes**. Uma demanda em linguagem natural ("quero um endpoint de estorno no PagaFacil") passa por
especificação, arquitetura, estimativa, aprovação humana do plano, geração de código numa branch, revisão, testes no
sandbox e segurança em paralelo com consenso ponderado, documentação, auditoria de fidelidade e autorização humana da
entrega, até o PR no repositório sandbox. Empresa, times e dados são **fictícios** (NovaForja Software).

| | |
|---|---|
| Agentes | Tech Lead (supervisor) e 10 especialistas: Requisitos, Arquiteto, Estimador, Gerador, Revisor, QA, Segurança, Documentação, Avaliador/Auditor e Entrega; mais 2 líderes de célula na versão hierárquica |
| Comunicação | A2A (Agent Card, `message/send`, `message/stream`, `input-required`) entre agentes; MCP entre agentes e ferramentas |
| Coordenação | Agent Router com grafo de capacidades, Blackboard com controlador, consenso ponderado, watchdog com retry adaptativo, Árvore de Supervisão com `AgentTool` |
| Controle humano | H1 (aprovar, editar ou rejeitar o plano) e H2 (autorizar a entrega vendo a auditoria), escalonamento, orçamento |
| Produção | LangGraph Agent Server (assistants, threads, runs), Supabase com PGVector, LangSmith, sandbox Docker sem rede |
| Modelos | Claude (Anthropic), Qwen 2.5 14B local (Ollama) ou **modo demonstração** sem chave |

```mermaid
flowchart TD
    IN["Pedido"] --> AR{"Agent Router<br/>grafo de capacidades"}
    AR -->|consulta| CONS["Tech Lead ReAct (etapa 1)"]
    AR -->|demanda| TRI["Triagem: duplicidade"]
    TRI --> PLAN["Requisitos → Arquiteto → Estimador"]
    PLAN --> H1{{"H1: plano"}}
    H1 --> GER["Gerador"]
    GER --> Q["Revisor ‖ QA ‖ Segurança"] --> CON{"Consenso ponderado"}
    CON -->|ajustar| GER
    CON -->|aprovar| DOC["Documentação"] --> AUD["Auditor de fidelidade"]
    AUD --> H2{{"H2: entrega"}} --> ENT["Entrega: PR e backlog"]
```

## Documentação

| Documento | Conteúdo |
|---|---|
| [Relatório técnico (PDF)](relatorio/adriano_carvalho_ai-agents_langgraph-multiagent.pdf) | Domínio, decomposição, decisões bloco a bloco, avaliação, limitações e evidências |
| [Arquitetura de agentes](docs/arquitetura-agentes.md) | Como os 13 agentes são construídos e conversam entre si, e o caminho de uma demanda, passo a passo, nas duas versões |
| Notebooks de evidência: [06](notebooks_doc/06_bloco1_stategraph.ipynb), [07](notebooks_doc/07_bloco2_supervisor.ipynb), [08](notebooks_doc/08_bloco3_interoperabilidade.ipynb), [09](notebooks_doc/09_bloco4_producao_avaliacao.ipynb), [10](notebooks_doc/10_bloco5_pattern_first.ipynb) | Um por bloco da rubrica, executados em modo demonstração, com os números das execuções reais |
| [Planejamento](docs/plano-implementacao.md) e resultados por fase: [1](docs/fase1-fundacao.md), [2](docs/fase2-especificacao-geracao.md), [3](docs/fase3-revisao.md), [4](docs/fase4-qualidade.md), [5](docs/fase5-controle-entrega.md), [6](docs/fase6-avaliacao-producao.md), [7](docs/fase7-redesenho-pattern-first.md) | O que foi construído, medido e corrigido em cada fase |
| [Registro no LangSmith](docs/registro-langsmith.md) | Dataset, avaliadores, experimentos, fila de anotação e traces do erro corrigido |
| [Juiz automático](docs/juiz-automatico.md) | Como funciona, como foi implementado e como foi desenvolvido o LLM-as-judge |
| Roteiros do vídeo: [10 min](docs/roteiro-video-10min.md) e [40 min](docs/roteiro-video-40min.md) | O que a demonstração mostra, cena a cena e com tempo, nas duas durações |
| [Manual do usuário](notebooks_doc/manual_agente.md) | A interface (chat da etapa 1 e página da fábrica multiagente) e o passo a passo de uma demanda |
| [Estrutura do projeto](notebooks_doc/estrutura_projeto.md) e [estrutura de dados](notebooks_doc/estrutura_dados.md) | Pastas, arquivos, bancos, esquemas e o quadro compartilhado |
| [Etapa 1](docs/etapa1-readme.md) | O README do agente único (notebooks 01 a 05) |

## Instalação

1. **Python 3.12** e, no VS Code, as extensões **Python** e **Jupyter**.
2. Ambiente virtual e dependências:
   ```bash
   python3.12 -m venv .venv
   ```
   ```bash
   .venv/bin/pip install -r requirements.txt
   ```
3. `.env`: copie `.env.example`. **Sem preencher nada, tudo roda em modo demonstração.** Para modelo real, ponha
   `LLM_PROVIDER=anthropic` e a `ANTHROPIC_API_KEY`, ou `LLM_PROVIDER=ollama` com o Ollama no ar
   (`ollama pull qwen2.5:14b`).
4. Na primeira execução, os modelos locais da Hugging Face são baixados (embeddings ~470 MB, NLI ~1,1 GB).
5. Opcionais: **Docker** (sandbox dos testes do QA sem rede), **uv** (sandbox local, sem Docker), **Supabase CLI**
   (`supabase start`, para `RAG_BACKEND=supabase`).

## Como executar

| O quê | Comando |
|---|---|
| Notebooks 06 a 10 | abrir no VS Code com o kernel do `.venv` e executar de cima a baixo (modo demonstração por padrão; a variável `MODO` da 1ª célula troca o provedor) |
| Interface Streamlit | `.venv/bin/streamlit run app.py` → página **Fabrica multiagente** no menu lateral |
| Testes (modo demonstração, sem custo) | `.venv/bin/python -m pytest -q` |
| Agent Server de demonstração (especialistas, sem `.env`) | `.venv/bin/python scripts/servidor_demonstracao.py` → `http://127.0.0.1:2024` |
| Agent Servers da fábrica (especialistas e supervisor) | ver [fase 2, "Como rodar"](docs/fase2-especificacao-geracao.md#como-rodar) e [fase 7, F7.5](docs/fase7-redesenho-pattern-first.md#verificação) (3 servidores na versão hierárquica) |
| Avaliação no dataset (LangSmith ou local) | `.venv/bin/python scripts/avaliar_fabrica.py --sistema multiagente` (`--local`, `--casos ...`, `--sem-juiz`) |
| Comparação agente único × multiagente | `.venv/bin/python scripts/comparar_sistemas.py` |
| Comparação LangGraph × CrewAI | `scripts/preparar_celula_qualidade.py`, `comparacao/langgraph_celula.py`, `comparacao/crewai_celula.py` (ambiente `.venv-crewai`) e `scripts/comparar_frameworks.py` |
| Relatório em PDF | `.venv/bin/python scripts/gerar_relatorio.py` (pandoc e Google Chrome) |

### Modo demonstração (alternativa *dummy*)

Sem chave, `fabrica_agentica/demo/modelo_demo.py` substitui o LLM por um modelo roteirizado que fala os mesmos
protocolos (tool calling, saída estruturada, streaming), e as APIs externas usam respostas reais gravadas em
`fabrica_agentica/demo/fixtures/`. Grafos, A2A, checkpoints, interrupts, quadro, consenso, watchdog, lint (ruff),
testes (pytest), SAST (bandit), SQL e FAISS são os reais. O repositório sandbox do GitHub é privado; por isso o espelho
local é criado da semente versionada `dados/sandbox/fabrica-agentica-sandbox.bundle` (a `main` do sandbox). Os
notebooks usam `fabrica_agentica.demo.ambiente.preparar()`, que isola backlog, Store, checkpoints e workspaces numa pasta
temporária: nada em `dados/` é alterado. As respostas do modo demonstração começam com `[modo demonstração]`.

## Segurança

- Chaves só no `.env` (nunca versionado; fora da imagem Docker pelo `.dockerignore`).
- **Nenhum efeito colateral sem autorização humana:** push, PR, issues e registro no backlog só depois do H2, e a
  escrita real no GitHub ainda exige `GITHUB_ESCRITA_REAL=1`. O token dos agentes é restrito ao repositório sandbox.
- Allowlist de ferramentas por agente; só o Gerador altera código, e só dentro do workspace da demanda (fora de `.git/`).
- SQL só de leitura, com LIMIT forçado, também atrás do MCP. RAG no Supabase com RLS (o papel `anon` só lê).
- Testes do código gerado em container sem rede, só leitura, 1 GB, 1 CPU e timeout.
- Orçamento por demanda (tokens e tempo); ampliar é decisão humana.
- O índice FAISS é carregado com `allow_dangerous_deserialization=True` porque é gerado pelo próprio projeto; nunca
  carregue índices de terceiros assim.

## Mapa rubrica → evidência

| Bloco | Item | Onde |
|---|---|---|
| 1 | `StateGraph` com nós e arestas | notebook 06 §1; `agentes/tech_lead/grafo.py` |
| 1 | Checkpointer e threads | notebook 06 §3 |
| 1 | Trimming, filtering e merging | notebook 06 §4; `agentes/tech_lead/historico.py` |
| 1 | LLM Call, Chain e Router | notebook 06 §5 |
| 1 | ReAct com `ToolNode` e `tools_condition` | notebook 06 §2 |
| 1 | Plan-and-Execute comparado (e ordem fixa) | notebook 06 §6 e §7; `agentes/tech_lead/plan_execute.py` |
| 2 | Supervisor com subgraphs | notebook 07 §1 e §2; `agentes/tech_lead/supervisor.py` |
| 2 | Padrão de workflow (híbrido: sequencial, reflexão, paralelo) | notebook 07 §3 |
| 2 | Comparação com outro orquestrador | notebook 07 §4; [fase 2, F2.9](docs/fase2-especificacao-geracao.md#f29-comparação-de-orquestradores) |
| 2 | Protocolo de cooperação com memória compartilhada | notebook 07 §5; `grafo/estado.py` |
| 2 | Verificação cruzada que muda o resultado | notebook 07 §3 e §6 |
| 3 | A2A | notebook 08 §1 (troca ao vivo); `a2a/transporte.py` |
| 3 | ACP | notebook 08 §2 |
| 3 | Saída estruturada e streaming | notebook 08 §3; notebook 07 §2 |
| 3 | Checkpoint humano (interrupt, authorize, resume) | notebook 08 §4; vídeo |
| 3 | Double-texting | notebook 08 §5 |
| 3 | Guardrails e riscos (autonomia, decepção, responsabilização) | notebook 08 §6; [fase 5, F5.8 e F5.9](docs/fase5-controle-entrega.md#f58-guardrails) |
| 4 | Deployment (LangGraph Platform) | notebook 09 §1; `langgraph.json`, `servidores/` |
| 4 | LangSmith | notebook 09 §3; [registro](docs/registro-langsmith.md) |
| 4 | Supabase com PGVector | notebook 09 §2; `supabase/migrations/`, `ferramentas/vetores.py` |
| 4 | Dataset e avaliadores multiagente | notebook 09 §4; `evals/` |
| 4 | Três granularidades | notebook 09 §5 |
| 4 | Erro real diagnosticado e corrigido com tracing | notebook 09 §7; [fase 6, F6.8](docs/fase6-avaliacao-producao.md#f68-erros-reais-em-produção) |
| 5 | Padrão nomeado por mecanismo | notebook 10 §1 |
| 5 | Parte reconstruída | notebook 10 §2; `agent_router.py`, `grafo/controle.py` |
| 5 | Consenso ponderado | notebook 10 §3; `grafo/consenso.py` |
| 5 | Auditor e watchdog | notebook 10 §4; `a2a/watchdog.py`, `agentes/avaliador_auditor/` |
| 5 | Diagnóstico e redesenho hierárquico com `AgentTool` | notebook 10 §5 e §6; `agentes/base/agent_tool.py`, `agentes/base/coordenador.py` |
| 5 | Comparação de frameworks | notebook 10 §7; `comparacao/` |

## Uso de IA

Projeto desenvolvido com apoio do **Claude Code** (Anthropic), conforme a política "Sinal Verde" da disciplina. O
relatório técnico detalha onde e como a ferramenta foi usada e como os resultados foram verificados: testes
automatizados, execuções reais medidas e conferência das afirmações contra os dados.
