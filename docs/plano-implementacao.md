# AI Software Factory — Planejamento de Implementação

Etapa 2 (disciplina Arquiteturas Multiagentes com LangGraph) · 26/11/2026 · entrega em 14/12/2026

Este planejamento segue as 6 fases do [Plano de Evolução](plano-evolucao.md) e cobre os 29 itens de rubrica do [Enunciado](Enunciado%20Projeto%20AM.md). O Tech Lead da etapa 1 vira o supervisor. Cada especialista é um agente autônomo: tem grafo, prompt, ferramentas e memória próprios, e conversa com o supervisor pelo protocolo A2A.

## 1. Resumo

| Item | Valor |
|---|---|
| Agentes novos | **12**: 10 especialistas (fases 1 a 6) e 2 coordenadores intermediários (redesenho hierárquico, fase 7) |
| Agente adaptado | 1: o Tech Lead da etapa 1, que passa a ser o supervisor |
| Total no sistema final | 13 agentes, cada um publicado como *assistant* no LangGraph Agent Server |
| Comunicação agente ↔ agente | A2A (JSON-RPC, `message/send` e `message/stream`) pelo endpoint nativo `/a2a/{assistant_id}` do Agent Server; supervisor e especialistas em Agent Servers separados (:2025 e :2024) |
| Comunicação agente ↔ ferramenta | MCP (3 servidores: backlog, GitHub, conhecimento) |
| Infraestrutura | Tudo local: Agent Server pelo `langgraph dev` (conta gratuita do LangSmith, sem licença), Supabase com PGVector e sandbox de testes em Docker |
| Código gerado | Branches e PRs reais no repositório `DriccoC/fabrica-agentica-sandbox`, sempre depois de aprovação humana |
| Fases | 8: as 6 do plano de evolução e mais 2 exigidas pelo enunciado (redesenho pattern-first e entregáveis) |
| Marco do MVP | 04/12, ao fim da fase 3 |

### Decisões tomadas com o Adriano (26/11)

1. Cada agente é um *assistant* próprio no Agent Server, com Agent Card e endpoint A2A nativos.
2. O plano cobre os 10 especialistas do plano de evolução, com um ponto de corte definido no MVP.
3. A produção roda local, com custo zero e reprodutível pelo professor. Atualização de 26/11: a conta do LangSmith é gratuita, e o Agent Server em Docker (`langgraph up`) exige plano Plus. Por isso o Agent Server roda com `langgraph dev`, e o Docker fica para o Supabase e o sandbox.
4. O Gerador abre PRs reais no repositório sandbox.

### Ajustes em relação ao plano de evolução

| Ponto | No plano de evolução | Neste planejamento | Motivo |
|---|---|---|---|
| Posição da Documentação | Em paralelo com Testes e Segurança (texto e fase 4) e depois da aprovação (diagrama) | Depois do consenso de qualidade e antes do Auditor | Documentar código que ainda pode ser rejeitado gasta tokens à toa. O humano aprova o pacote completo: código, documentação e auditoria |
| Arquiteto e Estimador | Fora das 6 fases | Fase 2 | No fluxo, os dois ficam antes do Gerador |
| Avaliador | Um agente (LLM-as-judge) | O mesmo agente com 2 *skills* A2A: `auditar_fidelidade` (online, no grafo) e `julgar_saida` (offline, nos datasets) | O enunciado exige um auditor (Instruction Fidelity Auditing). Duas *skills* num agente evitam criar um agente a mais sem ganho |
| Nomes de pastas | `tech-lead-multiagente/src/...`, em inglês | Pacote `fabrica_agentica/`, em português | O plano permite seguir a estrutura da etapa 1, e o código e os testes atuais estão em português |
| Agentes coordenadores | Não previstos | 2 coordenadores na fase 7 | O enunciado pede o redesenho hierárquico com `AgentTool` |

## 2. Arquitetura

### 2.1 Visão de implantação

```mermaid
flowchart LR
    U(["Pessoa usuária"]) --> UI["Streamlit<br/>chat · progresso por agente · aprovações"]
    UI -->|"LangGraph SDK: threads, runs, stream"| TL

    subgraph AS["LangGraph Agent Server (langgraph dev)"]
        TL["Tech Lead<br/>supervisor"]
        subgraph ESP["Especialistas autônomos: 1 assistant, 1 Agent Card e 1 endpoint /a2a cada"]
            REQ["Requisitos"]
            ARQ["Arquiteto"]
            EST["Estimador"]
            GER["Gerador de Código"]
            REV["Revisor de Código"]
            QA["QA / Testes"]
            SEG["Segurança"]
            DOC["Documentação"]
            ENT["Entrega"]
            AUD["Avaliador / Auditor"]
        end
    end
    TL <-->|"A2A JSON-RPC: message/send, message/stream"| ESP

    subgraph MCP["Servidores MCP"]
        M1["mcp-backlog<br/>banco do time"]
        M2["mcp-github<br/>issues, branches, PR"]
        M3["mcp-conhecimento<br/>RAG do manual e do código"]
    end
    ESP -->|MCP| MCP
    TL -->|MCP| M1

    PG[("Persistência do Agent Server<br/>threads, checkpoints, filas de runs")]
    SB[("Supabase + PGVector<br/>MAN-01 a MAN-07 e código")]
    SX["Sandbox Docker<br/>sem rede, com timeout"]
    GH["GitHub<br/>fabrica-agentica-sandbox"]
    LS["LangSmith<br/>tracing, datasets, avaliadores"]

    AS --- PG
    M3 --- SB
    QA --> SX
    M2 --> GH
    AS -.->|traces| LS
```

- **Agentes:** cada especialista é um `StateGraph` registrado no `langgraph.json` e servido pelo Agent Server como *assistant*. O servidor publica o Agent Card em `/.well-known/agent-card.json?assistant_id=<agente>` e o endpoint A2A em `/a2a/<agente>`. O `contextId` do A2A vira o `thread_id` do especialista, o que dá a cada um uma memória privada por demanda.
- **Supervisor:** o Tech Lead descobre os especialistas lendo os Agent Cards (registro de agentes). O roteamento decide com base nas *skills* publicadas, e não em `if/else`.
- **Ferramentas:** ficam em servidores MCP (FastMCP), desacopladas dos agentes, como o plano de evolução prevê. A2A liga agente a agente; MCP liga agente a ferramenta.

### 2.2 Fluxo de uma demanda (versão 1: supervisor, fases 1 a 6)

```mermaid
flowchart TD
    IN["Pedido no chat"] --> TRI["Tech Lead: triagem<br/>duplicidade, issues, backlog"]
    TRI -->|duplicada| RESP["Responde com o chamado existente"]
    TRI -->|nova| REQ["Requisitos"]
    REQ -->|"input-required: pergunta ao usuário"| TRI
    REQ --> ARQ["Arquiteto"] --> EST["Estimador"]
    EST --> H1{{"H1: aprovar plano e alocação<br/>interrupt, editar, resume"}}
    H1 -->|rejeitar| FIM1["Encerra com o motivo"]
    H1 -->|"aprovar ou editar"| GER["Gerador de Código"]
    GER -->|"fan-out com Send"| REV["Revisor"] & QA["QA / Testes"] & SEG["Segurança"]
    REV & QA & SEG -->|fan-in| CON{"Consenso ponderado"}
    CON -->|"ajustar, iteração < 3"| GER
    CON -->|"indeciso ou iteração = 3"| ESC["Escala ao humano"]
    CON -->|aprovar| DOC["Documentação"]
    DOC --> AUD["Auditor de fidelidade"]
    AUD --> H2{{"H2: autorizar PR e registro<br/>interrupt, authorize, resume"}}
    H2 -->|autorizar| ENT["Entrega: branch, PR, issue, backlog"]
    H2 -->|rejeitar| GER
    ENT --> OUT["Saída estruturada e links"]

    classDef humano fill:#fde8c8,stroke:#c26a00,stroke-width:2px,color:#222
    class H1,H2,ESC humano
```

Toda seta entre especialistas passa pelo Tech Lead. Cada especialista devolve o resultado ao supervisor, que grava no estado compartilhado e escolhe o próximo passo. O diagrama omite essas voltas para ficar legível.

### 2.3 Troca A2A entre o supervisor e um especialista

```mermaid
sequenceDiagram
    participant TL as Tech Lead (supervisor)
    participant RQ as Requisitos (assistant no Agent Server)
    TL->>RQ: GET /.well-known/agent-card.json?assistant_id=requisitos
    RQ-->>TL: Agent Card: skills, streaming true
    TL->>RQ: message/stream (contextId = demanda-042, skill especificar_demanda)
    RQ-->>TL: status working (SSE)
    RQ-->>TL: status input-required: "Qual projeto: Portal ou PagaFacil?"
    TL->>RQ: message/send (mesmo taskId, resposta do usuário)
    RQ-->>TL: artifact PlanoTrabalho (JSON) e status completed
```

Exemplo de Agent Card (os campos de *skills* entram pelo `metadata.a2a` do *assistant*):

```json
{
  "name": "Requisitos",
  "description": "Transforma uma demanda em épico, histórias com critérios Gherkin, tarefas e specs, seguindo o MAN-06.",
  "url": "http://localhost:2024/a2a/requisitos",
  "version": "1.0.0",
  "capabilities": {"streaming": true},
  "defaultInputModes": ["text/plain", "application/json"],
  "defaultOutputModes": ["application/json"],
  "skills": [
    {"id": "especificar_demanda", "name": "Especificar demanda", "description": "Gera PlanoTrabalho e specs com critérios de aceite", "tags": ["requisitos", "gherkin"]},
    {"id": "esclarecer_requisito", "name": "Esclarecer requisito", "description": "Pede ao solicitante o dado que falta (estado input-required)", "tags": ["negociacao"]}
  ]
}
```

### 2.4 Versão 2: redesenho hierárquico com `AgentTool` (fase 7)

```mermaid
flowchart TD
    TL["Tech Lead<br/>supervisor de topo"]
    TL -->|AgentTool| LP["Líder de Planejamento"]
    TL -->|AgentTool| LE["Líder de Engenharia"]
    TL -->|AgentTool| DOC["Documentação"]
    TL -->|AgentTool| AUD["Avaliador / Auditor"]
    TL -->|AgentTool| ENT["Entrega"]
    LP -->|AgentTool| REQ["Requisitos"]
    LP -->|AgentTool| ARQ["Arquiteto"]
    LP -->|AgentTool| EST["Estimador"]
    LE -->|AgentTool| GER["Gerador"]
    LE -->|AgentTool| REV["Revisor"]
    LE -->|AgentTool| QA["QA / Testes"]
    LE -->|AgentTool| SEG["Segurança"]
    WD["Watchdog: timeout e retry adaptativo<br/>em toda chamada AgentTool"] -.- TL
```

Na versão 1, o Tech Lead coordena 10 especialistas diretamente: concentra a carga cognitiva (todo resultado entra no contexto dele) e é ponto único de falha. Na versão 2, ele coordena 5 subordinados. As células de Planejamento e de Engenharia resolvem o próprio trabalho (o laço Gerador ↔ Revisor e o consenso ficam dentro da célula de Engenharia) e devolvem só o resultado consolidado. Cada `AgentTool` embrulha um agente A2A como ferramenta LangChain, com o esquema de entrada tirado do Agent Card. Esse é o padrão de subagentes que a LangChain recomenda depois de descontinuar o `langgraph-supervisor`, e a comparação entre a versão 1 (`Command(goto)`) e a versão 2 (`AgentTool`) entra no relatório.

Uma alternativa sem coordenadores seria o Tech Lead chamar todos os especialistas como `AgentTool` direto. Ela tem só um nível de hierarquia e não resolveria a sobrecarga, por isso não foi escolhida.

## 3. Catálogo de agentes

| # | Agente (`assistant_id`) | Responsabilidade | *Skills* A2A | Ferramentas (MCP ou locais) | Reaproveita da etapa 1 | Modelo |
|---|---|---|---|---|---|---|
| 0 | `tech_lead` (adaptado) | Triagem e duplicidade, roteamento por *skills*, consolidação do estado, pontos de aprovação humana | `atender_demanda` | `buscar_issues_github`, `consultar_backlog_sql` (mcp-backlog), cliente A2A | prompts, intenção, verificação de duplicidade | Sonnet |
| 1 | `requisitos` | Demanda → épico, histórias em Gherkin, tarefas e specs; pede esclarecimento quando falta dado | `especificar_demanda`, `esclarecer_requisito` | `decompor_demanda`, `buscar_manual_engenharia` (mcp-conhecimento) | `decompor_demanda`, `PlanoTrabalho` | Sonnet |
| 2 | `arquiteto` | Propõe a solução técnica e registra o ADR no formato do MAN-07 | `propor_solucao`, `registrar_adr` | RAG do manual e do código, `consultar_pypi`, `comparar_versoes` | `consultar_pypi`, `comparar_versoes` | Sonnet |
| 3 | `estimador` | Estima esforço, verifica a capacidade da sprint e sugere quem assume cada tarefa | `estimar_esforco`, `sugerir_alocacao` | `calcular_capacidade_sprint`, `consultar_feriados`, `consultar_backlog_sql` | fórmula do MAN-06 e capacidade | Haiku |
| 4 | `gerador` | Implementa a spec numa branch de trabalho do repositório sandbox e aplica os ajustes pedidos | `implementar_spec`, `aplicar_ajustes` | ler e escrever arquivos (só dentro do workspace), git local, RAG do código | — | Sonnet |
| 5 | `revisor` | Revisa qualidade, padrões (MAN-02) e bugs e devolve um parecer estruturado | `revisar_diff` | `ruff`, métricas de complexidade, RAG do manual | — | Sonnet |
| 6 | `qa` | Gera testes unitários e de integração e executa no sandbox | `gerar_testes`, `executar_testes` | sandbox Docker com `pytest` e cobertura | — | Sonnet |
| 7 | `seguranca` | Procura dependências vulneráveis, falhas de código (SAST) e segredos expostos | `auditar_seguranca` | `consultar_vulnerabilidades`, `classificar_cvss`, `bandit`, varredura de segredos | OSV, CVSS, regra do MAN-04 | Haiku |
| 8 | `documentacao` | Escreve README, changelog e descrição do PR | `documentar_entrega` | modelos de texto, `git diff` | — | Haiku |
| 9 | `entrega` | Depois da autorização: cria branch, commit e PR, abre a issue e registra no backlog | `abrir_pr`, `registrar_backlog` | mcp-github, mcp-backlog | `acoes.executar_registro`, abertura de issues | Haiku |
| 10 | `avaliador_auditor` | Online: confere se a entrega respeita as instruções originais (Instruction Fidelity Auditing). Offline: juiz LLM dos datasets | `auditar_fidelidade`, `julgar_saida` | verificador NLI e de coerência, rubricas | `verificacao/` (NLI e coerência) | Sonnet |
| 11 | `lider_planejamento` (fase 7) | Coordena Requisitos, Arquiteto e Estimador como `AgentTool` | `planejar_demanda` | AgentTool dos 3 especialistas | — | Sonnet |
| 12 | `lider_engenharia` (fase 7) | Coordena Gerador, Revisor, QA e Segurança, com o laço de reflexão e o consenso | `construir_e_validar` | AgentTool dos 4 especialistas | — | Sonnet |

As 12 ferramentas da etapa 1 ficam distribuídas entre os especialistas. Cada um recebe de 2 a 5, em vez de o Tech Lead carregar todas no mesmo prompt. Essa redução é um dos argumentos da decomposição no relatório.

### O que torna cada agente autônomo

- **Grafo próprio:** cada agente é um `StateGraph` com ciclo ReAct (`ToolNode` e `tools_condition`). Os agentes mais simples usam um grafo especializado.
- **Prompt e modelo próprios:** cada um tem prompt, modelo e limite de tokens configurados por agente (`ANTHROPIC_MODEL_<AGENTE>`).
- **Memória privada:** uma thread por demanda no Agent Server (o `contextId` do A2A) e um namespace próprio no `Store`. Exemplo: o Revisor guarda os problemas recorrentes do time.
- **Contrato público:** o Agent Card define entradas, saídas e *skills*. O supervisor não conhece o código interno do especialista, só o contrato.
- **Teste isolado:** cada agente tem testes que rodam sem o supervisor, chamando o próprio grafo ou o endpoint A2A dele.

## 4. Protocolo de cooperação

### 4.1 Memória compartilhada (Blackboard) e memória privada

O estado do supervisor é o quadro compartilhado (Blackboard). É um modelo Pydantic `EstadoFabrica`, dividido em seções, e cada seção tem um único agente que pode escrever nela.

| Seção do Blackboard | Quem escreve | Quem lê |
|---|---|---|
| `demanda`, `triagem` | Tech Lead | todos |
| `especificacao` (PlanoTrabalho, specs) | Requisitos | Arquiteto, Estimador, Gerador, QA, Auditor |
| `arquitetura` (ADR) | Arquiteto | Gerador, Revisor, Documentação |
| `estimativa` (pontos, capacidade, alocação) | Estimador | Tech Lead, Entrega |
| `codigo` (branch, diff, iteração) | Gerador | Revisor, QA, Segurança, Documentação |
| `pareceres.revisor`, `pareceres.qa`, `pareceres.seguranca` | o respectivo agente | Tech Lead (consenso), Gerador |
| `consenso` | Tech Lead | Gerador, Auditor |
| `documentacao` | Documentação | Entrega, Auditor |
| `auditoria` | Auditor | Tech Lead, pessoa aprovadora |
| `aprovacoes` (H1, H2: quem decidiu, quando e o quê) | pessoa usuária, por interrupt e resume | todos |
| `entrega` (links de PR e issue) | Entrega | Tech Lead |
| `custos` (tokens e tempo por agente) | todos, só por acréscimo | Tech Lead, Avaliador |

- **Regra de escrita:** um *reducer* recusa a gravação de um agente fora das seções dele. Isso responde ao risco "estado compartilhado inconsistente" do plano de evolução.
- **Memória privada:** o histórico de raciocínio do especialista e as observações de ferramentas ficam na thread dele no Agent Server e nunca voltam ao supervisor. Só o artefato final volta.
- **Memória compartilhada de longo prazo:** o `Store` guarda `("fabrica", "adrs")`, `("fabrica", "padroes_time")` e `("fabrica", "historico_demandas")`.

### 4.2 Mensagens A2A

- **Envio:** `message/stream` quando o supervisor quer mostrar o progresso (Gerador, QA) e `message/send` nos demais casos.
- **Conteúdo:** uma `TextPart` com a instrução e o JSON da tarefa (`TarefaA2A`: skill, entradas, limites de tokens e de tempo, `demanda_id`). A resposta é um artefato JSON validado por esquema Pydantic. Se o Agent Server não aceitar `DataPart`, o JSON vai dentro da `TextPart` (ver o spike F1.6).
- **Negociação assíncrona:** a tarefa passa por `submitted`, `working`, `input-required`, `completed` e `failed`. O `input-required` é produzido por um `interrupt()` dentro do especialista. Exemplo: o Requisitos pergunta qual é o projeto, e o supervisor repassa a pergunta ao usuário.
- **Rastreabilidade:** toda mensagem é registrada com agente de origem, agente de destino, `contextId`, `taskId`, duração e custo. Isso alimenta a análise de responsabilização.

### 4.3 Consenso ponderado no portão de qualidade

Revisor, QA e Segurança podem divergir de verdade. Exemplo: os testes passam, mas o Revisor reprova o padrão de código. Cada um vota `aprovar` (+1) ou `ajustar` (−1) e informa uma confiança de 0 a 1.

| Votante | Peso | Justificativa |
|---|---|---|
| QA / Testes | 0,40 | Evidência executada (testes rodaram de verdade) |
| Revisor | 0,35 | Julgamento qualitativo, mais subjetivo |
| Segurança | 0,25, com **veto** | Veto quando há CVSS ≥ 7,0 (regra do MAN-04) ou segredo exposto |

- **Fórmula:** `placar = Σ peso × confiança × voto`.
- **Decisão:**
  - Com veto da Segurança, a decisão é ajustar.
  - Com placar ≥ +0,20, a decisão é aprovar.
  - Com placar ≤ −0,20, a decisão é ajustar e o código volta ao Gerador.
  - Entre esses valores, ou na 3ª iteração, a decisão sobe para o humano.
- **Registro:** os pesos são calibrados na fase 6 com o dataset, e o critério fica documentado no relatório.

### 4.4 Pontos de aprovação humana

| Ponto | Quando | Modalidades | Opções da pessoa |
|---|---|---|---|
| H1 | Depois do Estimador | `interrupt` e `resume` | aprovar, editar (histórias, pontos, alocação) ou rejeitar |
| H2 | Depois do Auditor, antes da Entrega | `interrupt`, `authorize` e `resume` | autorizar a criação de PR, issue e registro, ou rejeitar com motivo (volta ao Gerador) |
| Escalonamento | Consenso indeciso ou 3ª iteração | `interrupt` | decidir o voto, encerrar ou dar mais uma iteração |

A decisão fica gravada em `aprovacoes`, com a identidade de quem aprovou.

### 4.5 Double-texting (pedidos sobrepostos na mesma conversa)

A estratégia usa o `multitask_strategy` do Agent Server:

| Situação | Estratégia | Motivo |
|---|---|---|
| Mensagem nova enquanto uma demanda está em execução | `enqueue` | Não perde trabalho: o código já gerado e os pareceres continuam |
| Mensagem nova enquanto H1 ou H2 aguarda decisão | `reject`, com resposta explicando que existe uma aprovação pendente | Evita que um texto solto seja lido como aprovação |
| Comando explícito "cancelar demanda" | `rollback` | Descarta a execução, com registro no log de auditoria |

Cada chamada A2A aos especialistas usa um `contextId` próprio da demanda, então não há sobreposição dentro deles.

## 5. Plano de desenvolvimento

As fases 1 a 6 seguem o plano de evolução, com os critérios de aceite dele. As fases 7 e 8 vêm do enunciado. Cada fase termina com testes verdes e um notebook de evidência.

| Fase | Período | Agentes novos | Blocos do enunciado |
|---|---|---|---|
| 1. Fundação | 26/11 a 28/11 | — (Tech Lead reescrito) | Bloco 1 |
| 2. Especificação e geração | 29/11 a 02/12 | Requisitos, Arquiteto, Estimador, Gerador | Bloco 2 |
| 3. Revisão (**MVP**) | 03/12 a 04/12 | Revisor | Bloco 2 (verificação cruzada) |
| 4. Qualidade em paralelo | 05/12 a 06/12 | QA, Segurança, Documentação | Blocos 2 e 5 (consenso) |
| 5. Controle e entrega | 07/12 a 09/12 | Entrega, Avaliador/Auditor | Bloco 3 |
| 6. Avaliação e produção | 09/12 a 11/12 | — | Bloco 4 |
| 7. Redesenho pattern-first | 11/12 a 12/12 | Líder de Planejamento, Líder de Engenharia | Bloco 5 |
| 8. Entregáveis | 13/12 a 14/12 | — | Relatório, LangSmith e vídeo |

### Fase 1: Fundação (26/11 a 28/11)

Objetivo do plano: migrar o agente atual para um nó do grafo e criar o estado compartilhado tipado.

- F1.1 Reescrever o Tech Lead como `StateGraph` explícito, sem `create_agent`: nó `aparar_historico` (`trim_messages`), nó `raciocinar` (LLM com ferramentas), `ToolNode` e `tools_condition`.
- F1.2 Persistir entre execuções com checkpointer e threads: `SqliteSaver` no modo local e Postgres no Agent Server. Demonstrar a retomada de uma conversa interrompida.
- F1.3 Gerenciar o histórico com trimming, filtering (descartar `ToolMessage` antigas) e merging (`merge_message_runs`).
- F1.4 Classificar a arquitetura no espectro LLM Call, Chain e Router. Hipótese a confirmar: o agente da etapa 1 é um Router (intenção e escolha de ferramenta) com um laço ReAct.
- F1.5 Implementar o Tech Lead em Plan-and-Execute e comparar com o ReAct reconstruído em 10 demandas (corretude, latência, nº de chamadas). O Reflexion entra na fase 3, no par Gerador e Revisor. Testar também a ordem fixa da primeira chamada (checar duplicidade antes de tudo) e medir o ganho de latência.
- F1.6 **Spike de infraestrutura:**
  - Subir `langgraph dev` com 2 grafos de teste.
  - Ler o Agent Card e trocar mensagens A2A (`message/send` e `message/stream`).
  - Testar `DataPart` e o estado `input-required`.
  - Rodar o `langgraph up` em Docker.

  Se algo falhar, o plano B é publicar o A2A com o `a2a-sdk` à parte.
- F1.7 Criar o `EstadoFabrica` (Blackboard) com o *reducer* que recusa escrita fora da seção do agente.
- F1.8 Ampliar o modo demonstração (`demo/`) para o grafo novo e manter os 32 testes atuais passando.

**Aceite:** o comportamento da etapa 1 se mantém no novo grafo. Os testes antigos e os novos passam em modo demo. A troca A2A funciona no spike.

**Resultado:** [fase1-fundacao.md](fase1-fundacao.md).

### Fase 2: Especificação e geração (29/11 a 02/12)

Objetivo do plano: adicionar Analista de Requisitos e Gerador de Código. Arquiteto e Estimador entram aqui também.

- F2.1 Pacote base de agente (`fabrica_agentica/agentes/base/`): grafo ReAct, Agent Card, contrato de entrada e saída e transporte duplo.
  - **Modo local:** o especialista roda como subgrafo no mesmo processo. Atende ao item "supervisor com subgraphs" e permite os testes e o modo dummy.
  - **Modo A2A:** é o padrão em produção.
- F2.2 Supervisor com `Command(goto=...)` e **Agent Router**: um LLM com saída estruturada (`DecisaoRoteamento`) escolhe o especialista pelas *skills* dos Agent Cards.
- F2.3 Agente Requisitos, reaproveitando `decompor_demanda` e o RAG do manual. Inclui a *skill* de esclarecimento (`input-required`).
- F2.4 Agente Arquiteto, com ADR no formato do MAN-07.
- F2.5 Agente Estimador, reaproveitando a capacidade do MAN-06 e a alocação via SQL.
- F2.6 Semear o repositório sandbox com um serviço pequeno (API do PagaFacil em FastAPI, com testes), para o Gerador ter onde trabalhar.
- F2.7 Agente Gerador: workspace isolado (clone do sandbox), ferramentas de arquivo restritas ao workspace e commits numa branch local.
- F2.8 Registrar os 5 grafos no `langgraph.json`, com script que preenche o `metadata.a2a` de cada *assistant* (*skills* do Agent Card).
- F2.9 Comparação escrita entre LangGraph, AutoGen e OpenAI Agents SDK. Critérios:
  - estado explícito e checkpoint;
  - aprovação humana nativa;
  - suporte a A2A;
  - deployment;
  - observabilidade;
  - controle do fluxo;
  - dependência de fornecedor.

  Inclui a justificativa para ficar no LangGraph.
- F2.10 Documentar o protocolo de cooperação: Blackboard, memória privada e contrato A2A.

**Aceite:** uma demanda simples vira spec e código. O fluxo funciona nos dois modos, subgrafo local e A2A.

**Resultado:** [fase2-especificacao-geracao.md](fase2-especificacao-geracao.md).

### Fase 3: Revisão (03/12 a 04/12) — marco do MVP

Objetivo do plano: adicionar o Revisor e o laço de reflexão com limite de iterações.

- F3.1 Agente Revisor, com parecer estruturado (`ParecerRevisao`: aprovado, ajustes e severidade).
- F3.2 Laço de reflexão no padrão Reflexion: o Revisor critica e o Gerador revisa, com no máximo 3 iterações, e depois escalona ao Tech Lead e ao humano.
- F3.3 Evidência de que a coordenação muda o resultado: as mesmas 5 demandas com e sem Revisor, medindo defeitos e aderência à spec.
- F3.4 Streaming do fluxo no Streamlit: painel por agente, com eventos `updates` e `custom` do grafo e o SSE do A2A.

**Aceite:** o laço converge ou escalona corretamente. Daqui em diante, a maior parte dos blocos 1 e 2 da rubrica já está demonstrável.

**Resultado:** [fase3-revisao.md](fase3-revisao.md).

### Fase 4: Qualidade em paralelo (05/12 a 06/12)

Objetivo do plano: adicionar Testes, Segurança e Documentação.

- F4.1 Agente QA: gera testes e executa em container `python:3.12-slim` sem rede, com limite de memória e timeout de 120 s.
- F4.2 Agente Segurança: OSV e CVSS da etapa 1, mais `bandit` e varredura de segredos.
- F4.3 Fan-out com `Send` para Revisor, QA e Segurança, e fan-in no Tech Lead.
- F4.4 Consenso ponderado (seção 4.3), com testes para empate, veto e maioria.
- F4.5 Agente Documentação, chamado depois do consenso.

**Aceite:** os três pareceres (Revisor, QA e Segurança) chegam ao Tech Lead no mesmo ciclo, e o consenso decide.

**Resultado:** [fase4-qualidade.md](fase4-qualidade.md).

### Fase 5: Controle e entrega (07/12 a 09/12)

Objetivo do plano: adicionar human-in-the-loop, memória, MCP e o agente de Entrega.

- F5.1 Pontos H1 e H2 com interrupt, authorize e resume, exercitados numa execução real pela interface.
- F5.2 Servidores MCP (FastMCP): `mcp-backlog`, `mcp-github` e `mcp-conhecimento`. Os agentes passam a usar as ferramentas por `langchain-mcp-adapters`.
- F5.3 Memória de longo prazo no `Store`: namespaces compartilhados e privados (seção 4.1).
- F5.4 Agente Entrega: branch, commit, PR e issue no sandbox, mais o registro no backlog, só depois de H2.
- F5.5 Agente Avaliador/Auditor, *skill* `auditar_fidelidade`: lista cada instrução original (demanda, regras do manual, restrições de aprovação) com um veredito e a evidência. O resultado aparece na tela do H2.
- F5.6 Double-texting conforme a seção 4.5.
- F5.7 Saída estruturada final (`EntregaFabrica`: plano, ADR, PR, pareceres, auditoria, custos), transmitida em streaming.
- F5.8 Guardrails:
  - **Preventivos:** lista de ferramentas permitidas por agente, SQL só de leitura, sandbox sem rede, escrita só no workspace, orçamento de tokens por demanda e limite de iterações.
  - **Monitores em tempo real:** Auditor, Segurança e monitor de custo.
  - **Fallback humano:** escalonamento.
- F5.9 Análise escrita de riscos ligada ao sistema real:
  - **Autonomia versus controle:** o que o sistema pode fazer sem aprovação.
  - **Decepção:** por exemplo, o Gerador afirmar que os testes passam sem rodar. A mitigação é o QA executar de verdade e o Auditor conferir a afirmação com a evidência.
  - **Responsabilização:** trilha de auditoria A2A, identidade de quem aprova e uma matriz de responsabilidades.
- F5.10 Avaliação escrita do ACP (protocolo de transação econômica). A conclusão provável é que ele não se aplica hoje, porque nenhum agente compra ou vende serviço. O texto discute quando passaria a se aplicar: compra de computação ou de APIs pagas sob o orçamento por demanda.

**Aceite:** uma demanda completa chega a um PR no sandbox com aprovação humana.

**Resultado:** [fase5-controle-entrega.md](fase5-controle-entrega.md).

### Fase 6: Avaliação e produção (09/12 a 11/12)

Objetivo do plano: montar o dataset de casos, ativar o Avaliador e comparar com o agente único. Mais a infraestrutura de produção do bloco 4.

- F6.1 Deployment local: Agent Server com `langgraph dev` (persistência em disco), usando assistants, threads, runs e A2A pela API. Gerar também a imagem de produção com `langgraph build`, para mostrar que o sistema está pronto para implantação. Rodar essa imagem exige licença (plano Plus do LangSmith), por isso ela não é o caminho principal.
- F6.2 Supabase local (Supabase CLI) com PGVector. Migrar o índice FAISS do manual para lá e indexar o código do sandbox para o RAG do Gerador e do Arquiteto.
- F6.3 LangSmith em todo o sistema: o `contextId` do A2A vira thread no tracing, com uma tag por agente.
- F6.4 Dataset `fabrica-demandas` com cerca de 20 demandas: casos com duplicidade conhecida, demandas simples e médias, uma dependência com CVE plantada e uma demanda ambígua (que gera `input-required`).
- F6.5 Avaliadores em três granularidades:

  | Granularidade | Avaliadores |
  |---|---|
  | Resposta final | LLM-as-judge (aderência à spec, via `julgar_saida`); heurísticos (PR aberto, testes passam) |
  | Passo | Gherkin válido (heurístico); CVE detectada (heurístico); capacidade exata (heurístico); qualidade do ADR (juiz) |
  | Trajetória | sequência de agentes esperada (`agentevals`); limite de iterações; transições sem perda de dados |

  Uma fila de anotação humana cobre 5 casos.
- F6.6 Comparação entre o agente único e o multiagente, com as métricas do plano de evolução e a mesma LLM base.
- F6.7 Calibrar os pesos do consenso e os timeouts do watchdog com os dados medidos.
- F6.8 Monitorar a execução em produção (Docker) com tracing, achar um erro real, corrigir e registrar o antes e depois com os links dos traces.

**Aceite:** relatório comparativo com as métricas definidas e um erro real diagnosticado e corrigido.

**Resultado:** [fase6-avaliacao-producao.md](fase6-avaliacao-producao.md).

### Fase 7: Redesenho pattern-first (11/12 a 12/12)

- F7.1 Auditoria escrita que nomeia o padrão de cada mecanismo de coordenação:

  | Mecanismo | Padrão |
  |---|---|
  | Escolha do especialista pelas *skills* | Agent Router |
  | Delegação e composição | Supervisor |
  | `EstadoFabrica` | Blackboard |
  | Portão de qualidade | Consenso |
  | Alocação de tarefas | Contract-Net, se reconstruída; senão "não se aplica", com justificativa |
  | Swarm | não se aplica, com justificativa |

- F7.2 Reconstruir a parte que não corresponde de fato ao padrão nomeado. A candidata é o roteamento ou o Blackboard. Exemplo: o supervisor passa a decidir o próximo agente pelo estado do quadro (painel de controle do Blackboard), e não por uma sequência fixa.
- F7.3 Watchdog Timeout com retry adaptativo em toda chamada A2A:
  - timeout = max(base, 1,5 × p95 móvel);
  - até 3 novas tentativas com backoff exponencial;
  - modelo de contingência;
  - circuit breaker por agente.
- F7.4 Diagnosticar as limitações da versão 1 (sobrecarga e ponto único de falha) com dados da fase 6: tamanho do contexto do Tech Lead e falhas em cascata.
- F7.5 Redesenho hierárquico (seção 2.4): `AgentTool` mais os coordenadores `lider_planejamento` e `lider_engenharia`.
- F7.6 Comparação de frameworks num componente representativo, a célula de Engenharia (Revisor, QA e Segurança com consenso), implementada também em CrewAI. Comparar controle de estado, consenso explícito, HITL, tracing, linhas de código, latência e custo, e justificar por escrito.

**Aceite:** auditoria escrita, uma parte reconstruída, versão hierárquica funcionando e comparação de frameworks justificada.

**Resultado:** [fase7-redesenho-pattern-first.md](fase7-redesenho-pattern-first.md).

### Fase 8: Entregáveis (13/12 a 14/12)

- F8.1 Notebooks de evidência, um por bloco:
  - `06_bloco1_stategraph`
  - `07_bloco2_supervisor`
  - `08_bloco3_interoperabilidade`
  - `09_bloco4_producao_avaliacao`
  - `10_bloco5_pattern_first`
- F8.2 Relatório técnico em PDF: `adriano_carvalho_ai-agents_langgraph-multiagent.pdf`, com a citação do uso de IA ("Sinal Verde").
- F8.3 Registro no LangSmith: dataset, avaliadores, experimentos e os traces do erro corrigido.
- F8.4 Roteiro do vídeo. Ele precisa mostrar a delegação com composição de volta, uma aprovação humana e o watchdog ou o Auditor em ação.
- F8.5 README, manual e estrutura de dados atualizados para a etapa 2, e modo dummy funcionando sem chaves.

**Resultado:** notebooks [06](../notebooks_doc/06_bloco1_stategraph.ipynb) a [10](../notebooks_doc/10_bloco5_pattern_first.ipynb) executados em modo demonstração (ambiente isolado em `fabrica_agentica/demo/ambiente.py`, semente do sandbox em `dados/sandbox/` e Agent Server de demonstração em `scripts/servidor_demonstracao.py`); [relatório em PDF](../relatorio/adriano_carvalho_ai-agents_langgraph-multiagent.pdf) gerado por `scripts/gerar_relatorio.py`; [registro no LangSmith](registro-langsmith.md); roteiros do vídeo de [10 min](roteiro-video-10min.md) e [40 min](roteiro-video-40min.md); [README](../README.md), [manual](../notebooks_doc/manual_agente.md) e estruturas atualizados; [juiz automático](juiz-automatico.md). Achado desta fase: o juiz escrevia a nota como 1, 10 ou 100 contra a própria justificativa, e o código a limitava a [0, 1]; a nota passou a ser calculada das listas do juiz, e as saídas gravadas foram rejulgadas (`scripts/rejulgar_saidas.py`). Com o juiz corrigido, a aderência no planejamento ficou em 0,87 (multiagente, fase 6), 0,90 (fase 7) e 0,67 (agente único): a conclusão de "qualidade empatada" da fase 6 foi revista.

### Plano de corte (se o prazo apertar em 04/12)

Os itens de rubrica não podem cair. O que pode ser simplificado sem perder nenhum item:

1. Arquiteto e Estimador viram *skills* do Requisitos.
2. A Documentação passa a ser um modelo de texto preenchido pelo Tech Lead.
3. O CrewAI é comparado só no Revisor, e não na célula inteira.

Tech Lead, Requisitos, Gerador, Revisor, QA, Segurança, Auditor e os dois coordenadores não podem ser cortados.

## 6. Matriz rubrica → fase

| Bloco | Item da rubrica | Fase | Evidência |
|---|---|---|---|
| 1 | `StateGraph` com nós e arestas | F1.1 | notebook 06, grafo desenhado |
| 1 | Checkpointer e threads | F1.2 | retomada de conversa |
| 1 | Trimming, filtering e merging | F1.3 | tamanho do contexto antes e depois |
| 1 | Classificação LLM Call, Chain e Router | F1.4 | texto no relatório |
| 1 | ReAct com `ToolNode` e `tools_condition` | F1.1 | grafo e trace |
| 1 | Reflexion ou Plan-and-Execute comparado | F1.5 e F3.2 | tabela comparativa |
| 2 | Supervisor com subgraphs | F2.1 e F2.2 | modo local e trace |
| 2 | Padrão de workflow (híbrido: sequencial, reflexão e paralelo) | F2 a F4 | diagrama 2.2 |
| 2 | Comparação com outro orquestrador | F2.9 | tabela de critérios |
| 2 | Protocolo de cooperação com memória compartilhada | F2.10 e F5.3 | seção 4.1 |
| 2 | Verificação cruzada que muda o resultado | F3.3 | com e sem Revisor |
| 3 | Convenções A2A | F1.6 e F2.8 | Agent Cards e mensagens no trace |
| 3 | Avaliação do ACP | F5.10 | texto no relatório |
| 3 | Saída estruturada e streaming | F3.4 e F5.7 | vídeo e `EntregaFabrica` |
| 3 | Checkpoint humano (interrupt, authorize e resume) | F5.1 | H1 e H2 em execução real |
| 3 | Double-texting | F5.6 | teste com mensagem sobreposta |
| 3 | Guardrails e riscos específicos | F5.8 e F5.9 | guardrail acionado e análise |
| 4 | Deployment no LangGraph Platform | F6.1 | Agent Server (`langgraph dev`) com assistants, threads e runs; imagem gerada com `langgraph build` |
| 4 | LangSmith | F6.3 | projeto de tracing |
| 4 | Supabase com PGVector | F6.2 | RAG migrado |
| 4 | Dataset e avaliadores multiagente | F6.4 e F6.5 | experimento no LangSmith |
| 4 | Três granularidades | F6.5 | resultados por resposta, passo e trajetória |
| 4 | Erro real corrigido com tracing | F6.8 | traces antes e depois |
| 5 | Padrão nomeado por mecanismo | F7.1 | tabela de auditoria |
| 5 | Parte reconstruída | F7.2 | diff e explicação |
| 5 | Consenso ponderado | F4.4 | testes e critério |
| 5 | Auditor ou Watchdog | F5.5 e F7.3 | os dois, com evidência no vídeo |
| 5 | Redesenho hierárquico com `AgentTool` | F7.4 e F7.5 | diagrama 2.4 e código |
| 5 | Comparação de frameworks | F7.6 | LangGraph e CrewAI |

## 7. Estrutura de pastas prevista

```
ai-software-factory/
├── langgraph.json                 # 11 grafos (13 na fase 7), um por agente
├── docker-compose.yml             # servidores MCP e sandbox de testes (Supabase sobe pelo CLI)
├── supabase/                      # configuração do Supabase local (CLI)
├── fabrica_agentica/
│   ├── agentes/
│   │   ├── base/                  # grafo ReAct, Agent Card, transporte local ou A2A
│   │   ├── tech_lead/             # supervisor: roteador, consenso, aprovações
│   │   ├── requisitos/  arquiteto/  estimador/  gerador/  revisor/
│   │   ├── qa/  seguranca/  documentacao/  entrega/  avaliador_auditor/
│   │   └── coordenadores/         # líderes de Planejamento e de Engenharia (fase 7)
│   ├── a2a/                       # cliente, registro de Agent Cards, AgentTool, watchdog
│   ├── grafo/                     # EstadoFabrica (Blackboard), reducers, consenso
│   ├── mcp_servidores/            # backlog, github, conhecimento (FastMCP)
│   ├── sandbox/                   # execução de testes em Docker sem rede
│   ├── guardrails/                # orçamento, permissões por agente, limites
│   ├── (módulos da etapa 1 mantidos para a comparação com o agente único)
├── evals/                         # datasets, avaliadores, comparação
├── notebooks_doc/                 # 01 a 05 (etapa 1) e 06 a 10 (etapa 2)
├── tests/                         # por agente, do supervisor e A2A, em modo demo
└── docs/                          # enunciado, planos, ADRs, relatório
```

## 8. Riscos do plano

| Risco | Impacto | Mitigação |
|---|---|---|
| Endpoint A2A do Agent Server sem suporte a `DataPart` ou a `input-required` | Médio | Spike na F1.6; plano B: JSON em `TextPart` ou servidor A2A com `a2a-sdk` |
| 18 dias para 12 agentes novos | Alto | Pacote base comum (F2.1), MVP em 04/12 e plano de corte |
| Latência e custo de cerca de 10 saltos A2A por demanda | Médio | Haiku nos agentes simples, orçamento por demanda, paralelismo e cache |
| Recursos da máquina (Agent Server, Postgres, Redis, Supabase e sandbox) | Médio | `langgraph dev` em memória no dia a dia; Docker completo só nas fases 6 a 8 |
| Código gerado inseguro | Alto | Sandbox sem rede, agente Segurança, H2 antes do PR e repositório sandbox isolado |
| Agent Server em Docker exige licença (plano Plus); a conta é gratuita | Resolvido em 26/11 | Agent Server com `langgraph dev`, mais imagem gerada com `langgraph build` |
| No `langgraph dev`, uma execução não espera outra do mesmo servidor (o supervisor travava esperando o especialista) | Resolvido em 26/11 | Dois Agent Servers: especialistas na :2024 e supervisor na :2025 (`servidores/`), ver [fase 2](fase2-especificacao-geracao.md) |
| O double-texting (`multitask_strategy`) é recurso do LangSmith Deployment | Médio | Validar no `langgraph dev` na F5.6; se faltar, implementar a estratégia no supervisor (fila por thread) |

## 9. Pré-requisitos e pendências

| # | Pendência | Responsável | Quando |
|---|---|---|---|
| 1 | ~~Ampliar o token do GitHub do sandbox para **Contents** e **Pull requests** (leitura e escrita)~~ **Resolvido em 27/11:** token ampliado e conferido sem escrever (`ls-remote`, `push --dry-run`, POST de PR recusado com 422). O PR real exige `GITHUB_ESCRITA_REAL=1`; o padrão segue 0 (PR simulado) | Adriano (credenciais) | para o PR real (`GITHUB_ESCRITA_REAL=1`) |
| 2 | ~~Instalar o Supabase CLI~~ **Resolvido em 27/11:** CLI 3.4 instalado e Supabase local no ar com PGVector (ver [fase 6](fase6-avaliacao-producao.md#f62-supabase-com-pgvector)) | Claude, com autorização | F6 |
| 3 | ~~Confirmar a chave do LangSmith no `.env` e criar o projeto `ai-software-factory`~~ **Resolvido:** chave válida e traces no projeto `ai-software-factory` (ver [fase 6](fase6-avaliacao-producao.md#f63-langsmith-em-todo-o-sistema)) | Adriano e Claude | F1 |
| 4 | ~~Semear o repositório sandbox com o serviço PagaFacil (F2.6)~~ **Resolvido na fase 2:** commit 5c38aa2 do sandbox ("serviço PagaFacil inicial"), também guardado na semente `dados/sandbox/fabrica-agentica-sandbox.bundle` | Claude, com autorização para o push | F2 |
| 5 | ~~Atualizar README, manual e referências para a etapa 2~~ **Resolvido em 28/11** (F8.5) | Claude, por instrução do Adriano | F8 |
| 6 | ~~Documentar o juiz automático (LLM-as-judge) num documento próprio: como funciona (rubricas, saída estruturada `JulgamentoSaida`, papel `juiz` do modelo, uso em `resposta_aderencia_spec` e `passo_qualidade_adr`, modo demonstração), como foi implementado (`julgar_saida` no Avaliador/Auditor, ligação com `evals/avaliadores.py` e com o LangSmith) e todo o processo de desenvolvimento (decisões, achados da fase 6 como a condescendência do Qwen como juiz, a relação com a fila de anotação humana e a calibração contra as notas humanas)~~ **Resolvido em 28/11:** [juiz-automatico.md](juiz-automatico.md). A calibração contra as notas humanas está pronta (`scripts/calibrar_juiz.py`) e espera as notas da fila | Claude, por pedido do Adriano | no final, junto da F8 |
| 7 | Dar as notas humanas (`aderencia_humana` e `trajetoria_humana`) nos 5 casos da fila `fabrica-revisao-humana` do LangSmith e rodar `scripts/calibrar_juiz.py`. A rubrica da fila (as duas chaves de 0 a 1, com o critério) foi gravada em 28/11 por `scripts/configurar_revisao_humana.py` | Adriano | antes da entrega |

## Fontes

- [Plano de Evolução](plano-evolucao.md) e [Enunciado do projeto](Enunciado%20Projeto%20AM.md).
- [A2A endpoint in Agent Server (LangChain)](https://docs.langchain.com/langsmith/server-a2a), consultado em 26/11/2026: endpoint `/a2a/{assistant_id}`, Agent Card em `/.well-known/agent-card.json`, `message/send` e `message/stream`, `contextId` mapeado para `thread_id`, exige `langgraph-api >= 0.4.21`.
- [Double-texting (LangChain)](https://docs.langchain.com/langsmith/double-texting), consultado em 26/11/2026: estratégias `reject`, `enqueue` (padrão), `interrupt` e `rollback`, recurso do LangSmith Deployment e do Agent Server.
- [Migrate from langgraph-supervisor (LangChain)](https://docs.langchain.com/oss/python/migrate/langgraph-supervisor).

Planejamento elaborado com apoio do Claude Code (Anthropic), conforme a política "Sinal Verde" da disciplina.
