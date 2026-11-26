# Fase 2: Especificação e geração — resultados

Fase 2 do [planejamento](plano-implementacao.md) (bloco 2 do enunciado). Critério de aceite do plano de evolução: uma demanda simples vira spec e código, nos dois modos de transporte (subgrafo local e A2A).

## O que foi construído

| Peça | Código | O que faz |
|---|---|---|
| Base dos especialistas | [`agentes/base/`](../fabrica_agentica/agentes/base/) | Contrato A2A (`TarefaA2A`, `RespostaAgente`), cartão do agente (`CartaoAgente` com skills) e o grafo genérico de especialista |
| Requisitos | [`agentes/requisitos/agente.py`](../fabrica_agentica/agentes/requisitos/agente.py) | Demanda → épico, histórias com critérios Gherkin, normas aplicáveis. Pede o projeto quando falta (`input-required`) |
| Arquiteto | [`agentes/arquiteto/agente.py`](../fabrica_agentica/agentes/arquiteto/agente.py) | ADR no formato do MAN-07, lendo o código atual do sandbox e as ADRs do manual |
| Estimador | [`agentes/estimador/agente.py`](../fabrica_agentica/agentes/estimador/agente.py) | Confere as estimativas, calcula a capacidade da sprint (MAN-06) e sugere a alocação |
| Gerador | [`agentes/gerador/agente.py`](../fabrica_agentica/agentes/gerador/agente.py) | Implementa a spec numa branch de trabalho do sandbox e faz o commit |
| Repositório | [`ferramentas/repositorio.py`](../fabrica_agentica/ferramentas/repositorio.py) | Espelho local do sandbox, ferramentas de leitura (main) e de escrita restritas ao workspace da demanda |
| Transporte | [`a2a/transporte.py`](../fabrica_agentica/a2a/transporte.py) | `TransporteLocal` (subgrafo) e `TransporteA2A` (Agent Server), com a mesma interface |
| Supervisor | [`agentes/tech_lead/supervisor.py`](../fabrica_agentica/agentes/tech_lead/supervisor.py) | Classificação, triagem de duplicidade, Agent Router, delegação, perguntas dos especialistas e consolidação |
| Servidores | [`langgraph.json`](../langgraph.json), [`servidores/`](../servidores/) | Os 5 grafos como assistants do Agent Server, com Agent Card e endpoint A2A |
| Scripts | [`registrar_agentes.py`](../scripts/registrar_agentes.py), [`verificar_fase2.py`](../scripts/verificar_fase2.py), [`sincronizar_sandbox.py`](../scripts/sincronizar_sandbox.py) | Publicação dos cartões, verificação de ponta a ponta e espelho do sandbox |

O sandbox ([DriccoC/fabrica-agentica-sandbox](https://github.com/DriccoC/fabrica-agentica-sandbox)) ganhou o serviço PagaFacil: API FastAPI de cobranças, com 6 testes e lint limpo, seguindo o MAN-02.

### Grafo de cada especialista

```mermaid
flowchart LR
    S([início]) --> RT["receber_tarefa<br/>DataPart tarefa → mensagem"]
    RT --> P["preparo (opcional)<br/>pedir dado com interrupt · workspace"]
    P --> R["raciocinar<br/>LLM com as ferramentas do agente"]
    R -->|tools_condition| F["ferramentas<br/>ToolNode"]
    F --> R
    R -->|"fim ou limite de rodadas"| E["entregar<br/>saída estruturada (Pydantic)"]
    E --> PE["pós-entrega (opcional)<br/>commit e conferência no git"]
    PE --> FIM([fim])
```

### Grafo do supervisor

```mermaid
flowchart TD
    S([início]) --> C{"classificar"}
    C -->|consulta| AC["atender_consulta<br/>Tech Lead ReAct da fase 1 (subgrafo)"]
    C -->|demanda| T["triagem<br/>issues + backlog"]
    T -->|duplicada| CO["consolidar"]
    T --> RO{"roteador<br/>Agent Router"}
    RO --> D1["delegar_requisitos"] & D2["delegar_arquiteto"] & D3["delegar_estimador"] & D4["delegar_gerador"]
    D1 & D2 & D3 & D4 -->|artefato no quadro| RO
    D1 -->|input-required| PU["perguntar_usuario<br/>interrupt e resume"]
    PU --> RO
    RO -->|concluir| CO
    AC --> FIM([fim])
    CO --> FIM
```

O supervisor usa os dois jeitos de compor subgrafos do LangGraph:
- **`atender_consulta`:** o grafo compilado do Tech Lead vira um nó, e as chaves `messages`, `intencao` e `entidades` são compartilhadas.
- **Especialistas:** cada um é chamado dentro de um nó de delegação, com estado próprio (`EstadoEspecialista`), e só a fatia do quadro do contrato entra nele.

### Implantação: dois Agent Servers

```mermaid
flowchart LR
    U(["cliente: SDK / Streamlit"]) -->|"threads e runs"| S2
    subgraph S2["Agent Server :2025 (servidores/supervisor)"]
        TL["tech_lead"]
    end
    subgraph S1["Agent Server :2024 (servidores/especialistas)"]
        RQ["requisitos"]
        AR["arquiteto"]
        ES["estimador"]
        GE["gerador"]
    end
    TL -->|"A2A message/send<br/>TextPart + DataPart tarefa"| S1
```

## Verificação

`scripts/verificar_fase2.py` roda a mesma verificação nos três modos e grava a evidência em `relatorio/etapa2/fase2_<modo>_<provedor>.json`:
1. Uma demanda completa do PagaFacil.
2. Uma demanda sem projeto, que faz o especialista pedir o dado.
3. A retomada com a resposta.

| Modo | Onde roda o supervisor | Onde rodam os especialistas | Resultado (modo demo) |
|---|---|---|---|
| `local` | neste processo | subgrafos neste processo | os testes (`tests/test_fase2_fabrica.py`) cobrem o fluxo |
| `cliente` | neste processo | Agent Server :2024, por A2A | rotas requisitos → arquiteto → estimador → gerador → concluir; `input-required` e retomada por A2A |
| `servidor` | Agent Server :2025 (assistant `tech_lead`) | Agent Server :2024, por A2A | mesmas rotas; a pergunta do Requisitos sobe pelo A2A, o supervisor pausa com `interrupt()` e retoma por `Command(resume)` na API de runs |

### Execução real com Claude (26/11/2026, modo servidor)

O supervisor rodou no Agent Server :2025, os especialistas no :2024, e todas as delegações foram por A2A. Evidência: [`relatorio/etapa2/fase2_servidor_anthropic.json`](../relatorio/etapa2/fase2_servidor_anthropic.json).

**Demanda:** "Quero um endpoint para estornar pagamentos já pagos no PagaFacil, devolvendo o valor ao pagador."

| Passo | Resultado | Tempo |
|---|---|---|
| Triagem | Nova; relacionou as issues #4 a #6 do PagaFacil, sem duplicidade | — |
| Agent Router | requisitos → arquiteto → estimador → gerador → concluir, sem nenhuma correção pelo guardrail; cada escolha tem justificativa no registro de rotas | — |
| Requisitos | Épico "Estorno de pagamentos via API REST PagaFacil", 3 histórias, 11 pontos, critérios Gherkin | 53.46 s |
| Arquiteto | ADR com novo status `ESTORNADO`, `POST /pagamentos/{id}/estornos` com `Idempotency-Key`, porta `GatewayDevolucao` e validação de JWT do Keycloak central (segue o ADR-012 do manual) | 53.8 s |
| Estimador | Estimativa e alocação a partir da capacidade calculada pela ferramenta | 18.82 s |
| Gerador | Branch `feat/d7e2206-endpoint-estornar-pagamentos-pagos-devolvendo`, commit `71e9e02`, 10 arquivos (+496 linhas): modelos, repositório, rotas, `devolucao.py`, `seguranca.py`, PyJWT no inventário de dependências e 2 arquivos de teste. Nenhum arquivo declarado sem alteração real | 103.62 s |
| Total da demanda | | 257.43 s |

O caso sem projeto também passou pelo A2A:
1. O Requisitos respondeu `input-required` em 10 s.
2. O supervisor pausou e repassou a pergunta.
3. Com a resposta "AppCampo", o supervisor retomou o especialista, e o fluxo seguiu até concluir sem o Gerador, porque o AppCampo não tem repositório.

**Conferência do código gerado.** Rodei os testes e o lint no workspace (em produção, isso será papel do QA e do Revisor, nas fases 3 e 4):
- **Testes:** passam 26 (os 6 originais e 20 novos).
- **Lint:** o `ruff` reprova com 5 erros F821, todos do mesmo problema. `Estorno` é usado nas anotações de `app/repositorio.py` sem ser importado. Em execução funciona, por causa do `from __future__ import annotations`, mas viola o MAN-02.

O que sobra é exatamente a falha que um gerador sozinho deixa passar e um revisor independente pega. Esse caso fica registrado como entrada da verificação cruzada da fase 3 (F3.3: com e sem Revisor).


## F2.9 Comparação de orquestradores

Critérios objetivos, avaliados em 26/11/2026:

| Critério | LangGraph | AutoGen / Microsoft Agent Framework | OpenAI Agents SDK |
|---|---|---|---|
| Situação do projeto | Ativo; Agent Server com assistants, threads, runs e A2A | AutoGen em modo de manutenção (sem novas funcionalidades); o sucessor, Microsoft Agent Framework, chegou à versão 1.0 em abril de 2026 | Ativo |
| Estado explícito e checkpoint | `StateGraph` tipado, reducers, checkpointer por thread, leitura e edição do estado | Estado da conversa entre agentes; no MAF, workflows com checkpoint | `RunState` serializável e sessions para histórico |
| Controle do fluxo | Arestas e `Command(goto)` definidos no código, mais decisões do LLM onde se quer | Conversa entre agentes (chat em grupo, seletor) ou workflows no MAF | Handoffs e agentes como ferramentas decididos pelo modelo |
| Aprovação humana | `interrupt()` e `Command(resume)` em qualquer nó, com aprovar, editar e rejeitar | Entrada humana no chat ou em workflows | Interrupções de aprovação de ferramenta e retomada do `RunState` |
| A2A | Nativo no Agent Server: Agent Card, `message/send`, `message/stream`, `input-required` (verificado no spike F1.6) | Anunciado no MAF ("interoperabilidade via A2A e MCP"); não confirmamos o suporte completo ao A2A 1.0 | Não encontramos suporte nativo na documentação |
| Observabilidade | LangSmith, já usado na etapa 1 | OpenTelemetry | Tracing próprio da OpenAI |
| Dependência de fornecedor | Qualquer modelo do LangChain (Claude, OpenAI, modo demo) | Vários modelos | Otimizado para OpenAI; outros modelos por adaptadores |
| Continuidade com a etapa 1 | Total: as ferramentas, os esquemas e o agente da etapa 1 entram como estão | Reescrita das ferramentas e do agente | Reescrita das ferramentas e do agente |

**Decisão: ficar no LangGraph.**
1. **Rubrica:** o enunciado pede o agente como `StateGraph` e o supervisor com subgraphs, e esses são os construtos nativos do LangGraph.
2. **A2A pronto e verificado:** o A2A nativo do Agent Server (Agent Card por assistant, `input-required` e retomada) é exatamente o protocolo pedido no bloco 3, e já foi testado no spike.
3. **Aprovação humana como estado do grafo:** o `interrupt()` funciona em qualquer nó, inclusive dentro de um especialista chamado por A2A, e a pausa sobrevive a reinícios do processo.
4. **Continuidade:** o agente da etapa 1 entra sem reescrita, rodando com Claude e com o modo demonstração.

O AutoGen fica de fora também por estar em manutenção. O OpenAI Agents SDK tem handoffs e aprovação de ferramentas bem resolvidos, mas não tem A2A nativo e é centrado nos modelos da OpenAI.

Fontes: [repositório do AutoGen](https://github.com/microsoft/autogen), [VentureBeat: Microsoft aposenta o AutoGen](https://venturebeat.com/ai/microsoft-retires-autogen-and-debuts-agent-framework-to-unify-and-govern), [Visual Studio Magazine: Agent Framework 1.0](https://visualstudiomagazine.com/articles/2026/04/06/microsoft-ships-production-ready-agent-framework-1-0-for-net-and-python.aspx), [OpenAI Agents SDK: human in the loop](https://openai.github.io/openai-agents-python/human_in_the_loop), [A2A no Agent Server](https://docs.langchain.com/langsmith/server-a2a).

## F2.10 Protocolo de cooperação

**Memória compartilhada (o quadro, padrão Blackboard).**
- O estado do supervisor tem uma seção por artefato, e cada seção tem um único dono ([`grafo/estado.py`](../fabrica_agentica/grafo/estado.py)). Uma escrita fora da própria seção é recusada.
- Cada escrita registra o autor e o horário. Na execução de teste, o histórico ficou assim: `tech_lead → demanda, triagem`, `requisitos → especificacao`, `arquiteto → arquitetura`, `estimador → estimativa` e `gerador → codigo`, mais as entradas de custos.
- O quadro é gravado como dicionário validado. Assim, o checkpoint local e o do Agent Server guardam só tipos simples.

**Memória privada (de cada especialista).**
- Cada especialista tem a própria thread por demanda. O `contextId` do A2A é um UUID derivado com `uuid5(demanda, agente)`.
- Ficam lá o raciocínio, as chamadas de ferramenta e as observações. Ao supervisor só volta o artefato final.

**Contrato de cada troca.**

| Direção | Conteúdo |
|---|---|
| Supervisor → especialista | TextPart com a instrução e a skill; DataPart `{"tarefa": TarefaA2A}` com `demanda_id`, `skill`, `entradas` (só as seções que o agente pode ler, `LEITURAS`) e `limite_iteracoes` |
| Especialista → supervisor | Artefato JSON no esquema do agente (`Especificacao`, `DecisaoArquitetura`, `Estimativa`, `CodigoGerado`), com estado `completed` |
| Especialista precisa de um dado | Estado `input-required`, com a pergunta num artefato de dados. O supervisor pausa (`interrupt`), repassa a pergunta à pessoa e retoma o especialista com a DataPart `{"resume": ...}` e o mesmo `taskId` |
| Falha | Estado `failed`, com o erro. O supervisor registra o custo e encerra a demanda com o aviso |

**Proteções nesta fase.**
- **Agent Router:** se o modelo escolhe um agente sem insumo ou já usado, a escolha é trocada pela ordem padrão e a rota fica marcada `corrigida=True`. Há teste para isso.
- **Especialistas:** cada um tem um limite de rodadas de ferramentas por tarefa.
- **Gerador:** só escreve dentro do workspace da demanda, nunca em `.git/`, e com no máximo 100 KB por arquivo. Clona de um espelho local e não tem credenciais do GitHub. A lista de arquivos alterados que ele entrega sai do `git diff` real, e o que ele declarou sem ter mudado aparece em `declarados_sem_alteracao`.
- **Push e PR:** não acontecem nesta fase. São do agente Entrega, depois da aprovação humana (fase 5).

## O que a fase mudou no plano

1. **Supervisor e especialistas em servidores separados:** no `langgraph dev`, uma execução não consegue esperar outra execução do mesmo servidor. O supervisor criava a tarefa A2A do especialista, mas ela só saía da fila depois que o supervisor terminava, o que travava tudo. Ligar `BG_JOB_ISOLATED_LOOPS` não resolveu. A solução foi dois Agent Servers (`servidores/especialistas` na :2024 e `servidores/supervisor` na :2025), cada um com a própria pasta, porque o caminho `.langgraph_api` é relativo à pasta de onde o servidor é iniciado. O desenho fica mais próximo de produção, com cada agente implantável à parte.
2. **Token dos agentes:** o `GITHUB_TOKEN` do `.env` (só Issues) não lê o código do sandbox, e isso é desejável. O espelho é criado sem ele, com a credencial do `gh` de quem roda o script. O token vai precisar de **Contents** e **Pull requests** na fase 5, para o agente Entrega publicar a branch e abrir o PR.
3. **Busca de assistant inexistente:** `/assistants/search` com um `graph_id` que não existe no servidor devolve 404, e não uma lista vazia. O registro de cartões trata esse caso.

## Como rodar

```bash
.venv/bin/python scripts/sincronizar_sandbox.py      # espelho local do sandbox (uma vez, ou para atualizar)
cd servidores/especialistas && ../../.venv/bin/langgraph dev --no-browser --port 2024
cd servidores/supervisor && FABRICA_TRANSPORTE=a2a FABRICA_A2A_URL=http://127.0.0.1:2024 ../../.venv/bin/langgraph dev --no-browser --port 2025
FABRICA_SERVIDORES=http://127.0.0.1:2024,http://127.0.0.1:2025 .venv/bin/python scripts/registrar_agentes.py
FABRICA_SUPERVISOR_URL=http://127.0.0.1:2025 .venv/bin/python scripts/verificar_fase2.py servidor
```

Sem chave da Anthropic, ou com `LLM_PROVIDER=demo` nos três comandos, tudo roda em modo demonstração. Os testes (`pytest -q`) usam o modo demonstração e um sandbox falso, sem rede.
