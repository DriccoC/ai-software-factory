# Fase 1: Fundação — resultados

Fase 1 do [planejamento](plano-implementacao.md) (bloco 1 do enunciado). Este documento registra o que foi construído, as medições e o que o teste de infraestrutura mudou no plano.

## F1.1 Tech Lead como `StateGraph` explícito

Código: [`fabrica_agentica/agentes/tech_lead/grafo.py`](../fabrica_agentica/agentes/tech_lead/grafo.py).

```mermaid
flowchart TD
    S([início]) --> AH["aparar_historico<br/>filtering dos passos antigos"]
    AH -->|"planejar_demanda e ordem fixa ligada"| PC["primeira_chamada<br/>capacidade + manual sem consultar o modelo"]
    AH -->|demais casos| R["raciocinar<br/>LLM com ferramentas, trimming e merging"]
    R -->|"tools_condition: tools"| PA{"portao_aprovacao"}
    R -->|"tools_condition: __end__"| F([fim])
    PC --> PA
    PA -->|"sem ferramenta que grava"| T["ferramentas<br/>ToolNode, 12 ferramentas"]
    PA -->|"interrupt: aprovar ou editar"| T
    PA -->|"interrupt: rejeitar"| R
    T --> R
```

- **Raciocínio e ação:** `tools_condition` faz a troca entre os dois por arestas condicionais, no lugar do laço interno do `AgentExecutor`.
- **Ferramenta que grava (`registrar_no_backlog`):** passa pelo portão de aprovação. O grafo pausa com `interrupt()` e é retomado com `Command(resume=...)`, e a pessoa pode aprovar, editar os argumentos ou rejeitar. Os testes cobrem os três casos: [`tests/test_fase1_grafo.py`](../tests/test_fase1_grafo.py).
- **Interface:** o motor novo (`grafo`) é o padrão no Streamlit. Os motores da etapa 1 (`executor` e `langgraph`) continuam disponíveis para a comparação.

## F1.2 Persistência entre execuções

O grafo é compilado com `SqliteSaver` (`dados/checkpoints_tech_lead.db`), e cada conversa é uma `thread_id`. O teste `test_conversa_retomada_em_outra_instancia` faz o seguinte:
1. Abre uma instância, conversa e descarta a instância.
2. Abre outra instância sobre o mesmo arquivo, como se o processo tivesse reiniciado.
3. Confirma que a conversa continua lá, isolada das outras threads.

O caso da aprovação mostra a retomada de ponta a ponta: o grafo pausa no portão, uma instância nova chama `decidir()` e a gravação acontece. No Agent Server (fase 6), o mesmo papel passa ao Postgres.

## F1.3 Histórico: filtering, trimming e merging

Código: [`fabrica_agentica/agentes/tech_lead/historico.py`](../fabrica_agentica/agentes/tech_lead/historico.py).

| Técnica | Onde atua | O que faz |
|---|---|---|
| Filtering | No estado (permanente), nó `aparar_historico` | Remove com `RemoveMessage` os passos intermediários (tool_calls e ToolMessage) dos turnos anteriores aos 2 mais recentes. Ficam a pergunta e a resposta de cada turno |
| Trimming | Só na chamada ao modelo | `trim_messages` corta o início para caber no orçamento (24 mil tokens por padrão), sempre começando numa mensagem humana para não separar `tool_use` de `tool_result` |
| Merging | Só na chamada ao modelo | `merge_message_runs` junta mensagens seguidas do mesmo papel, que aparecem quando um turno termina sem resposta (ex.: aprovação rejeitada) |

A filtragem não remove os passos dos 2 últimos turnos porque o usuário costuma pedir "registre o plano" logo depois de ver o plano. O plano está numa ToolMessage, e removê-la faria o modelo decompor a demanda de novo, gerando um plano diferente do que a pessoa aprovou.

Medição numa conversa de 6 turnos (modo demo):

| Situação | Mensagens | Tokens (aprox.) |
|---|---|---|
| Sem filtering (tudo acumulado) | 40 | 6.960 |
| Com filtering (estado persistido) | 20 | 2.758 |

## F1.4 Classificação no espectro LLM Call, Chain e Router

- **LLM Call:** não é o caso. O agente faz várias chamadas e usa ferramentas.
- **Chain:** o ciclo de `TechLeadAgentico.conversar` é uma sequência fixa definida no código (entender → lembrar → decidir → verificar → corrigir, se preciso → aprender). Essa parte é uma Chain.
- **Router:** no começo do ciclo, um LLM reconhece a intenção (`IntencaoEntidades`), e o resultado escolhe um entre dois caminhos pré-definidos: pedir esclarecimento ou seguir ao agente. Isso é um Router. A verificação também escolhe entre aceitar e corrigir, mas por regra, sem LLM.
- **Além do espectro:** dentro do passo "decidir", o modelo escolhe o próximo passo em laço (ReAct). Isso já é um agente, acima do Router.

**Conclusão:** o agente da etapa 1 é um **Router** que envolve um laço ReAct. O fluxo externo é fixo e só uma decisão é tomada por LLM. Na etapa 2, o grafo explícito deixa cada decisão visível como aresta, e o Tech Lead passa a ser supervisor. Isso o move para o padrão Supervisor e, na fase 7, para um Agent Router de fato.

## F1.5 ReAct × Plan-and-Execute e ordem de chamada fixa

Código: [`plan_execute.py`](../fabrica_agentica/agentes/tech_lead/plan_execute.py) e [`scripts/comparar_raciocinio.py`](../scripts/comparar_raciocinio.py). Resultados completos: [`relatorio/etapa2/bloco1_comparacao.json`](../relatorio/etapa2/bloco1_comparacao.json).

Execução real com Claude em 26/11/2026:
- **Demandas:** 10, cobrindo capacidade, simulação, vulnerabilidade, defasagem, norma, SQL, issues, feriados e 2 planejamentos.
- **Execuções:** 22. A ordem fixa só roda nos planejamentos.
- **Corretude:** um caso conta como correto quando usa as ferramentas esperadas e cita o fato esperado. Os fatos saem das próprias ferramentas, que são determinísticas.

| Arquitetura | Corretas | Latência média | Chamadas ao modelo | Ferramentas | Tokens médios |
|---|---|---|---|---|---|
| ReAct (StateGraph) | 10/10 | 10,1 s | 2,7 | 3,6 | 18.500 |
| Plan-and-Execute | 10/10 | 44,5 s | 10,4 | 5,9 | 55.412 |

Só as 2 demandas de planejamento:

| Arquitetura | Corretas | Latência média | Chamadas ao modelo | Ferramentas | Tokens médios |
|---|---|---|---|---|---|
| ReAct | 2/2 | 27,1 s | 5,0 | 11,0 | 42.526 |
| ReAct com primeira chamada fixa | 2/2 | 23,4 s | 5,0 | 8,0 | 38.610 |
| Plan-and-Execute | 2/2 | 113,4 s | 21,0 | 18,0 | 141.389 |

**Leitura dos números**

- **Corretude:** as duas arquiteturas acertaram tudo. O critério é grosso (ferramenta e fato), então não diferencia a qualidade dos planos.
- **Custo e tempo:** o Plan-and-Execute custou 4,4 vezes mais tempo e 3 vezes mais tokens em média. Nos planejamentos, a diferença chegou a 4,2 vezes no tempo e 3,3 vezes nos tokens.
- **Onde o Plan-and-Execute vai melhor:** o plano explícito e o replanejamento incorporam o que cada passo descobre. Na demanda de login, o replanejamento achou as issues #1 a #3 já abertas e mandou decompor "só o que falta, sem histórias duplicadas". Na demanda de PDF, viu que a sprint 5 do AppCampo está com saldo de −5 e mandou as histórias para o backlog. O ReAct também chegou a planos válidos, mas sem esse registro explícito de cada decisão.
- **Ordem de chamada fixa:** reduziu a latência dos planejamentos em 14% (27,1 s para 23,4 s), as ferramentas de 11 para 8 e os tokens em 9%. O ganho não veio de menos chamadas ao modelo (foram 5 nos dois casos), e sim de o modelo deixar de repetir buscas que a rodada fixa já fez. A amostra é pequena (2 demandas, 1 execução cada), mas a redução é mensurável e não custou corretude.

**Decisão para o domínio**

O Tech Lead continua em ReAct, com a primeira chamada fixa ligada nas demandas de planejamento. A maior parte dos pedidos ao Tech Lead é consulta curta (capacidade, norma, dependência), e nelas o ReAct responde em cerca de 5 s contra 20 a 50 s do Plan-and-Execute, com a mesma corretude.

O ponto forte do Plan-and-Execute (decompor antes de agir e replanejar com o que se descobre) não se perde. Na etapa 2 ele passa ao nível do sistema: o supervisor decompõe a demanda entre os especialistas e replaneja conforme os pareceres voltam, e cada especialista segue em ReAct no próprio escopo. O Reflexion entra na fase 3, no laço entre o Gerador e o Revisor.

## F1.6 Teste de infraestrutura: A2A no Agent Server

Código: [`spikes/a2a/`](../spikes/a2a/). Evidência: [`spikes/a2a/resultado_spike.json`](../spikes/a2a/resultado_spike.json). Servidor: `langgraph dev` (`langgraph-api 0.19.0`), com dois grafos determinísticos.

| Verificação | Resultado |
|---|---|
| Agent Card em `/.well-known/agent-card.json?assistant_id=<uuid>` | Funciona: nome, descrição, URL `/a2a/<uuid>`, streaming e esquema de entrada |
| `message/send` com `TextPart` | O texto vira `HumanMessage` no grafo; a resposta volta como artefato da tarefa (`completed`) |
| `DataPart` | Vira **chave de entrada do grafo**: `{"tarefa": {...}}` chega em `estado["tarefa"]` se o estado declarar a chave |
| `message/stream` (SSE) | Eventos `task`, `status-update` (`submitted`, `working`, `completed`) e `artifact-update` |
| `interrupt()` no especialista | A tarefa fica em `input-required`, com a pergunta num artefato de dados |
| Retomada | `DataPart {"resume": "Portal"}` com o mesmo `taskId` e `contextId` conclui a tarefa |
| `contextId` que não é UUID | Erro: o `contextId` vira `thread_id` e precisa ser UUID |

O que isso muda no plano:

1. **Contrato estruturado por `DataPart`:** o plano B (JSON dentro da `TextPart`) não é necessário. Cada especialista declara no estado a chave `tarefa` (Pydantic), e o supervisor envia o texto da instrução numa `TextPart` e a tarefa numa `DataPart`.
2. **`contextId`:** o identificador da demanda vira UUID com `uuid5`, sempre o mesmo para a mesma demanda.
3. **Skills do Agent Card:** o card nativo gera **uma** skill por *assistant*, com o nome e a descrição dele. Esses dois campos podem ser definidos pela API de *assistants*, mas a lista de skills não. As skills da fábrica ficam em `metadata.fabrica.skills` do *assistant*, e o registro do supervisor junta o card nativo com esses metadados. Testado com `PATCH /assistants/{id}`.
4. **Agent Server em Docker (`langgraph up`):** a documentação indica que ele exige chave do LangSmith num plano Plus ou superior, e a conta do projeto é gratuita. Decisão de 26/11: o Agent Server roda com `langgraph dev`, que já atende a assistants, threads, runs e A2A. A imagem de produção é gerada com `langgraph build` só para mostrar que o sistema está pronto para implantação. O Docker fica para o Supabase e o sandbox de testes.

## F1.7 Blackboard (`EstadoFabrica`)

Código: [`fabrica_agentica/grafo/estado.py`](../fabrica_agentica/grafo/estado.py).

- **Estrutura:** `QuadroFabrica` tem uma seção por artefato e um único dono por seção (`PERMISSOES`). O reducer `escrever_no_quadro` grava cada escrita, registra o autor e o horário e levanta `EscritaNaoPermitida` quando a escrita sai da seção do agente.
- **Leitura:** `fatia_para(quadro, agente)` devolve só as seções do contrato de leitura do agente. É o que o supervisor vai mandar na mensagem A2A.
- **Testes:** cobrem escrita permitida e recusada, seções acumulativas (custos) e o uso como estado de um `StateGraph`.

## F1.8 Modo demonstração e testes

- **Modo demonstração:** o grafo novo e o Plan-and-Execute rodam sem chave. O modelo roteirizado ganhou heurísticas para `PlanoExecucao` e `Replanejamento`.
- **Testes:** são 46 passando, os 32 da etapa 1 e 14 novos.
