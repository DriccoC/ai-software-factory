# Tech Lead Multiagente com LangGraph — Plano de Evolução

26/11/2026 · Adriano

> Cópia em Markdown do documento [Tech Lead Multiagente com LangGraph — Plano de Evolução](https://claude.ai/artifact/Bpz8c15nhM7VVqThVWDH8f) (Claude Docs), recuperada em 26/11/2026. O diagrama do grafo foi convertido para Mermaid a partir do original.

## Visão geral e objetivos

A etapa 2 transforma o agente único Tech Lead em um sistema multiagente em LangGraph, no qual o Tech Lead orquestra agentes especializados que cobrem o ciclo completo da demanda: da triagem à entrega do código revisado.

**Ponto de partida (etapa 1):** um agente Tech Lead autônomo que recebe solicitações via chatbot, consulta no banco de dados quem do time está disponível e verifica se já existe chamado aberto para o mesmo requisito, evitando duplicidade.

**Objetivos da etapa 2:**

- Manter o Tech Lead como orquestrador (supervisor) e delegar o trabalho a agentes especializados.
- Cobrir novas etapas: requisitos e specs, arquitetura, geração de código, testes, revisão, segurança, documentação e entrega.
- Adicionar controle humano nos pontos críticos, com aprovação antes de criar chamados ou abrir PRs.
- Medir o ganho do multiagente contra o agente único, com métricas e um conjunto de casos de teste.

**Escopo deste documento:** apenas planejamento. Nenhuma implementação está definida ainda.

## Arquitetura do grafo

*Arquitetura do grafo · 1 supervisor, 9 agentes e camadas transversais. Todo agente devolve o resultado ao Tech Lead, que decide o próximo passo.*

```mermaid
flowchart TD
    CB["Chatbot"] --> TL["<b>Tech Lead (supervisor)</b><br/>triagem · disponibilidade do time · estado compartilhado · rotas"]
    TL -- delega --> REQ["Requisitos"]
    REQ --> EST["Estimador"]
    EST --> ARQ["Arquiteto"]
    ARQ --> GER["Gerador de código"]

    subgraph PAR["Em paralelo, cada um devolve seu relatório ao Tech Lead"]
        REV["Revisor de código"]
        QA["QA / Testes"]
        SEG["Segurança"]
    end

    GER -- fan-out --> PAR
    PAR -- ajustes --> GER
    PAR -- fan-in --> APR["<b>Aprovação humana</b><br/>interrupt() + checkpoint"]
    APR --> DOC["<b>Documentação</b><br/>README, changelog, PR"]
    DOC --> ENT["<b>Entrega</b><br/>branch, PR e chamado"]

    subgraph TRANS["Camadas transversais"]
        CT["Avaliador (LLM-as-judge) · tracing · MCP · RAG · memória · guardrails"]
    end

    classDef supervisor stroke-width:2px
    classDef humano fill:#fde8c8,stroke:#c26a00,stroke-width:2px,color:#222
    class TL supervisor
    class APR humano
```

O Tech Lead recebe o pedido do chatbot e delega em sequência até o Gerador; depois dispara Revisor, QA e Segurança em paralelo. Ajustes voltam ao Gerador até o limite de iterações, e a aprovação humana é o único ponto em que o grafo pausa e espera uma pessoa (destacada em outra cor).

**Estado compartilhado (campos previstos):**

- Demanda original e resultado da triagem (chamados relacionados, duplicidade)
- Pessoas disponíveis e alocação sugerida
- Tarefas, specs e estimativa
- Decisão de arquitetura (ADR)
- Código gerado e número da iteração
- Relatórios de revisão, testes e segurança
- Status da aprovação humana e links de entrega (PR, chamado)

## Catálogo de agentes

São 11 agentes: o Tech Lead orquestra e 10 especialistas executam. Os três primeiros são os que você já planejava; os demais são sugestões para tornar o projeto mais completo.

| Agente | Responsabilidade | Entrada | Saída | Ferramentas principais |
| --- | --- | --- | --- | --- |
| Tech Lead (supervisor) | Orquestra o fluxo, decide a rota, consolida o estado | Pedido do chatbot | Plano e decisões de roteamento | Banco do time, busca de chamados (já existentes) |
| Analista de Requisitos | Transforma a demanda em tarefas e specs com critérios de aceite | Demanda validada | Lista de tarefas e specs | Base de conhecimento, RAG sobre docs |
| Gerador de Código | Implementa o código a partir da spec | Spec e contexto do repositório | Patch ou branch com código | RAG sobre código, sandbox, Git |
| Revisor de Código | Avalia qualidade, padrões e bugs e devolve feedback estruturado | Diff e spec | Aprovado ou lista de ajustes | Linters, análise estática, Git |
| Arquiteto | Propõe a solução técnica e registra decisões (ADR) | Specs | Desenho da solução e ADR | RAG sobre arquitetura existente |
| QA / Testes | Gera e executa testes unitários e de integração | Código e spec | Testes e relatório de execução | Sandbox, test runner |
| Segurança | Procura vulnerabilidades, dependências de risco e segredos expostos | Diff e dependências | Relatório de achados | SAST, scanner de dependências |
| Documentação | Escreve README, changelog e descrição do PR | Código aprovado e spec | Documentos e texto do PR | Git, templates |
| Estimador / Alocador | Estima esforço e sugere quem do time assume cada tarefa | Tarefas e disponibilidade | Estimativa e alocação | Banco do time, histórico de chamados |
| DevOps / Entrega | Cria branch, PR e chamado e acompanha o CI | Artefatos aprovados | PR e chamado abertos | API do Git e do gestor de chamados |
| Avaliador (LLM-as-judge) | Mede a qualidade das saídas do sistema contra critérios definidos | Saídas e casos de teste | Notas e métricas | Dataset de avaliação, tracing |

## Padrões modernos a incorporar

O diferencial para a apresentação está na combinação destes padrões, e não apenas em ter vários agentes.

- **Orquestração com grafo próprio:** um `StateGraph` com o Tech Lead como nó supervisor e rotas via `Command(goto=...)`. O pacote `langgraph-supervisor` [deixou de ser mantido ativamente](https://docs.langchain.com/oss/python/migrate/langgraph-supervisor); a recomendação oficial passou a ser o padrão de subagentes, em que o agente principal chama os especialistas como ferramentas. As duas abordagens são válidas e comparar ambas pode virar uma seção da apresentação.
- **Subgrafos:** cada especialista é um subgrafo com estado, prompt e ferramentas próprios, testável de forma isolada.
- **Estado compartilhado tipado:** um modelo Pydantic com demanda, specs, código, relatórios, iterações e status.
- **Loop de reflexão:** Gerador e Revisor iteram até aprovar ou atingir um limite, e então escalam para o Tech Lead e para um humano.
- **Paralelismo:** Revisor, Segurança e Testes rodam ao mesmo tempo (fan-out com `Send`, fan-in no Tech Lead).
- **Human-in-the-loop:** `interrupt()` com checkpointer persistente, para aprovar antes de criar chamado, abrir PR ou aceitar uma alocação.
- **MCP:** as integrações (banco do time, gestor de chamados, Git) ficam em servidores MCP, desacopladas dos agentes.
- **Memória:** curto prazo no checkpoint da conversa e longo prazo em um `Store` (decisões anteriores, padrões do time, histórico de chamados).
- **RAG:** busca sobre o código-fonte e a documentação do projeto para dar contexto ao Gerador e ao Arquiteto.
- **Guardrails:** limite de iterações e de tokens por demanda, execução de código apenas em sandbox e saídas estruturadas validadas por schema.
- **Observabilidade:** tracing de cada execução (por exemplo LangSmith ou Langfuse) para custo, latência e depuração.

## Estrutura de pastas sugerida

Cada agente fica isolado em seu próprio pacote, e o grafo principal só os conecta. Os nomes são uma proposta e podem seguir a estrutura que o projeto da etapa 1 já tiver.

```
tech-lead-multiagente/
├── src/
│   ├── graph/
│   │   ├── main_graph.py       # StateGraph principal e rotas
│   │   ├── state.py            # estado compartilhado (Pydantic)
│   │   └── routing.py          # decisões do supervisor
│   ├── agents/                 # cada pasta: subgrafo, prompts, tools
│   │   ├── tech_lead/          # agente da etapa 1, agora supervisor
│   │   ├── requirements/
│   │   ├── architect/
│   │   ├── code_generator/
│   │   ├── code_reviewer/
│   │   ├── qa_tests/
│   │   ├── security/
│   │   ├── documentation/
│   │   ├── estimator/
│   │   └── delivery/
│   ├── tools/                  # clientes MCP e integrações
│   ├── memory/                 # checkpointer e store de longo prazo
│   ├── rag/                    # indexação de código e docs
│   └── guardrails/             # limites, validações, sandbox
├── evals/
│   ├── datasets/               # casos de teste das demandas
│   └── judge/                  # agente avaliador e rubricas
├── tests/                      # testes unitários por agente
└── docs/                       # ADRs e material da apresentação
```

## Roadmap por fases

Seis fases, cada uma entregando algo demonstrável e terminando com um critério de aceite. Os prazos dependem do calendário da pós e ficam em aberto.

1. **Fundação:** migrar o agente atual para um nó do grafo e criar o estado compartilhado tipado. *Aceite:* o comportamento da etapa 1 se mantém no novo grafo.
2. **Especificação e geração:** adicionar Analista de Requisitos e Gerador de Código. *Aceite:* uma demanda simples vira spec e código.
3. **Revisão:** adicionar o Revisor e o loop de reflexão com limite de iterações. *Aceite:* o loop converge ou escala corretamente.
4. **Qualidade em paralelo:** adicionar Testes, Segurança e Documentação rodando em paralelo. *Aceite:* os três relatórios chegam ao Tech Lead no mesmo ciclo.
5. **Controle e entrega:** adicionar human-in-the-loop, memória, MCP e o agente de Entrega. *Aceite:* uma demanda completa chega a um PR com aprovação humana.
6. **Avaliação:** montar o dataset de casos, ativar o Avaliador e comparar com o agente único. *Aceite:* relatório comparativo com as métricas definidas.

## Avaliação: agente único vs multiagente

O argumento central da apresentação é mostrar, com dados, o que o multiagente melhora em relação à etapa 1. Para isso, as duas versões rodam sobre o mesmo conjunto de demandas, com a mesma LLM base.

| Métrica | O que mede | Como coletar |
| --- | --- | --- |
| Taxa de duplicidade evitada | Se chamados repetidos foram detectados | Casos com duplicatas conhecidas |
| Qualidade do código | Aprovação na revisão e testes que passam | Execução dos testes em sandbox |
| Aderência à spec | Se o resultado cumpre os critérios de aceite | Avaliador (LLM-as-judge) com rubrica |
| Iterações até aprovar | Quantos ciclos Gerador e Revisor precisam | Contador no estado do grafo |
| Custo por demanda | Tokens e valor gasto | Tracing |
| Latência | Tempo de ponta a ponta | Tracing |
| Intervenções humanas | Quantas vezes o humano precisou corrigir | Registro dos interrupts |

O multiagente deve custar mais e demorar mais por demanda; a hipótese a testar é que a qualidade e a aderência à spec compensam isso. Resultados negativos também rendem uma boa discussão acadêmica.

## Riscos e roteiro de apresentação

**Riscos principais e mitigação:**

- **Loops infinitos entre agentes:** limite de iterações e escalonamento para o humano.
- **Custo de tokens crescendo:** orçamento por demanda, modelos menores nos agentes simples e cache.
- **Código gerado inseguro ou incorreto:** execução apenas em sandbox, agente de Segurança e aprovação humana antes do PR.
- **Estado compartilhado inconsistente:** schema tipado e cada agente escrevendo só nos seus campos.
- **Escopo grande demais para o prazo:** as fases 1 a 3 já formam um MVP defensável; as fases 4 e 5 são incrementos.

**Roteiro sugerido para a apresentação:**

1. O problema e o agente único da etapa 1, com suas limitações.
2. A arquitetura multiagente e o diagrama do grafo.
3. Demonstração: uma demanda do chatbot até o PR, com uma aprovação humana.
4. Padrões modernos usados (subgrafos, paralelismo, HITL, MCP, memória).
5. Resultados da avaliação comparando agente único e multiagente.
6. Limitações, riscos e trabalhos futuros.

**Fonte:** [Migrate from langgraph-supervisor (documentação LangChain)](https://docs.langchain.com/oss/python/migrate/langgraph-supervisor), consultada em 26/11/2026.
