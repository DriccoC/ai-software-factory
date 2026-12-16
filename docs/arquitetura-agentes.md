# Arquitetura de agentes da AI Software Factory

Este documento de referência não faz parte do vídeo. Ele explica, passo a passo:

- como os agentes da fábrica são construídos;
- como eles conversam entre si;
- como uma demanda atravessa o sistema, do pedido ao pull request.

Cada mecanismo aponta para o arquivo em que está implementado. Os números de avaliação estão no
[relatório](../relatorio/adriano_carvalho_ai-agents_langgraph-multiagent.pdf); aqui o foco é o funcionamento.

## Sumário

1. [Visão geral](#1-visão-geral)
2. [As peças de base](#2-as-peças-de-base)
3. [Os 13 agentes](#3-os-13-agentes)
4. [Uma demanda do começo ao fim (versão 1)](#4-uma-demanda-do-começo-ao-fim-versão-1)
5. [A versão hierárquica (versão 2)](#5-a-versão-hierárquica-versão-2)
6. [Implantação: processos, servidores e dados](#6-implantação-processos-servidores-e-dados)
7. [Por que esta arquitetura](#7-por-que-esta-arquitetura)
8. [Mapa conceito → arquivo](#8-mapa-conceito--arquivo)

---

## 1. Visão geral

A fábrica recebe um pedido em linguagem natural ("quero bloquear o pagamento de faturas vencidas no PagaFacil") e o
leva até um pull request no repositório sandbox. No caminho, a demanda passa por:

- especificação;
- arquitetura;
- estimativa;
- código;
- revisão, testes e segurança;
- documentação;
- auditoria.

Duas decisões são sempre de uma pessoa: **H1**, aprovar o plano antes de qualquer código, e **H2**, autorizar a
entrega antes de qualquer efeito fora da fábrica.

São **13 agentes**, em três papéis:

| Papel | Agentes | O que faz |
|---|---|---|
| Supervisor | **Tech Lead** | Recebe a mensagem e decide o destino. Faz a triagem e controla o quadro compartilhado. Delega aos especialistas, conduz os pontos humanos e compõe a resposta. É o único agente que fala com a pessoa. |
| Especialistas (10) | Requisitos, Arquiteto, Estimador, Gerador, Revisor, QA, Segurança, Documentação, Avaliador/Auditor, Entrega | Cada um produz um artefato e só pode escrever na sua seção do quadro |
| Líderes de célula (2, só na versão 2) | Líder de Planejamento, Líder de Engenharia | Coordenam uma subárvore de especialistas e devolvem ao Tech Lead o resultado da célula |

Os mesmos especialistas funcionam em duas topologias:

- **Versão 1 (padrão):** supervisor com workflow híbrido. O Tech Lead fala diretamente com os 10 especialistas.
- **Versão 2 (hierárquica):** Árvore de Supervisão. O Tech Lead fala com 5 subordinados, dois deles líderes de
  célula, todos chamados por `AgentTool`.

A topologia é escolhida pela variável `FABRICA_ARQUITETURA` (`v1` ou `hierarquica`) ou pelo seletor "Arquitetura" da
interface.

```mermaid
flowchart LR
    P(["Pessoa"]) <-->|"pedido, perguntas,<br/>H1 e H2"| TL
    subgraph TL ["Tech Lead (supervisor)"]
        direction TB
        AR["Agent Router<br/>de entrada"] --> TRI["Triagem de<br/>duplicidade"] --> CTL["Controlador<br/>do quadro"]
    end
    CTL <-->|"lê e grava<br/>(em nome do autor)"| Q[("Quadro<br/>compartilhado")]
    CTL <-->|"TarefaA2A ⇄ RespostaAgente<br/>A2A ou subgrafo, com watchdog"| E["10 especialistas"]
    E -->|"MCP, só leitura"| M["backlog · conhecimento · github"]
    E --> W["workspace git e<br/>sandbox Docker"]
```

Em resumo:

- Os especialistas não se chamam entre si e não escrevem no quadro diretamente.
- O especialista devolve o artefato ao Tech Lead, e o Tech Lead o grava na seção daquele especialista, com ele como
  autor.
- Toda comunicação entre agentes segue um único contrato, descrito na seção 2.3.

---

## 2. As peças de base

Antes do fluxo, as peças que todos os agentes compartilham.

### 2.1 O grafo de um especialista

Nove especialistas nascem da mesma função, `construir_especialista`
([especialista.py](../fabrica_agentica/agentes/base/especialista.py)). O Entrega é a exceção: um grafo
determinístico, sem LLM (seção 3).

```mermaid
flowchart LR
    S((início)) --> RT["receber_tarefa"] --> PR["nós de preparo<br/>(opcionais)"] --> RA["raciocinar"]
    RA -->|"pediu ferramenta"| FE["ferramentas<br/>(ToolNode)"] --> RA
    RA -->|"rodada repetida"| AV["avisar_repeticao"] --> RA
    RA -->|"terminou ou<br/>chegou ao limite"| EN["entregar<br/>(saída estruturada)"] --> PE["pós-entrega<br/>(conferência em código)"] --> F((fim))
```

Passo a passo de uma tarefa dentro do especialista:

1. **`receber_tarefa`** transforma a tarefa recebida (a DataPart `tarefa` do A2A) numa mensagem `DADOS DA TAREFA
   (JSON, contrato A2A)`.
   - O id da mensagem é um `uuid5` do conteúdo, de modo que reenviar a mesma tarefa não a duplica.
   - Antes da tarefa entra a memória de longo prazo do agente, filtrada pelo projeto da demanda (seção 2.8).
2. **Nós de preparo**, quando o agente precisa deles:
   - O Requisitos tem `verificar_projeto`: se a demanda não diz o projeto, o nó chama `interrupt()` e pergunta.
     Pelo A2A, isso vira o estado `input-required`.
   - O Gerador tem `preparar_workspace`, que cria a branch de trabalho. Ele recusa a skill `aplicar_ajustes` se a
     tarefa vier sem a crítica da qualidade.
   - A Documentação tem `preparar`.
3. **`raciocinar` ⇄ `ferramentas`** é o ciclo ReAct do próprio especialista:
   - O modelo recebe as ferramentas com `bind_tools`, e o `tools_condition` decide entre agir e terminar.
   - O modelo não vê o histórico inteiro: vê `contexto_para_modelo`, que **apara** o início da conversa para caber
     num orçamento de tokens (*trimming*) e **mescla** mensagens seguidas do mesmo papel (*merging*). O estado
     guardado não muda.
4. **Dois guardrails na rota** depois de `raciocinar`:
   - **Limite de rodadas de ferramentas:** 12 por padrão, ajustável pelo campo `limite_iteracoes` da tarefa.
     Passou do limite, a tarefa vai para a entrega.
   - **Chamada repetida:** uma rodada que só repete as chamadas da rodada anterior, com os mesmos argumentos, não é
     executada. O modelo recebe um aviso de que o resultado não muda; se insistir, a tarefa vai para a entrega.
     Origem: na comparação com o CrewAI, o QA executou a mesma suíte de testes 18 vezes seguidas (F7.6).
5. **`entregar`** pede ao modelo o artefato final num esquema Pydantic, com
   `with_structured_output(..., method="json_schema")`.
   - O JSON vai para a chave `resultado` do estado e para o texto da última mensagem, que vira o artefato A2A.
   - Os tokens da tarefa são medidos pelo `usage_metadata`, ou estimados por caracteres ÷ 4 quando o provedor não
     informa.
   - Um resumo da entrega vai para a memória privada do agente.
6. **Pós-entrega** é a conferência determinística, em código, do que o modelo afirmou. Ela pode reescrever o
   artefato, como mostra a tabela a seguir.

| Agente | Conferência pós-entrega | O que ela impede (caso real) |
|---|---|---|
| Arquiteto | `conferir_dependencias`: toda biblioteca citada na demanda ou no texto do ADR é consultada na base OSV. Com CVSS ≥ 7,0, a versão é trocada pela estável mais recente sem vulnerabilidade alta, e a troca vira consequência registrada no ADR | ADR que dava a python-jose 3.5.0 (CVSS 9,3) como segura |
| Estimador | `conferir_origem_dos_numeros`: capacidade e saldo só valem se vieram de `calcular_capacidade_sprint` nesta conversa. Número diferente é substituído pelo da ferramenta e o artefato ganha um alerta | Saldo de sprint tirado de um exemplo do prompt |
| Gerador | `commitar`: faz o commit e troca a lista de arquivos declarada pelo `git diff` real; o que foi declarado e não mudou fica em `declarados_sem_alteracao` | Declarar 7 arquivos alterados que não existiam |
| Revisor | `conferir_lint`: roda o ruff, e cada erro vira achado bloqueante. Sem lint, o Revisor não aprova (falha fechada) | Aprovação com erro de lint |
| QA | `executar_e_conferir`: roda a suíte do projeto e os testes do QA no sandbox. Só aprova se executou e nada falhou | Testes escritos que ninguém executou |
| Segurança | `conferir_seguranca`: SAST (bandit), segredos e dependências (OSV). Calcula o veto: segredo exposto, CVSS ≥ 7,0 ou bandit de severidade e confiança altas | Aprovação sem as verificações |
| Documentação | `commitar_documentacao`: commit dos `.md` na mesma branch | — |
| Avaliador/Auditor | `conferir_processo`: acrescenta as instruções de processo conferidas sem LLM (os três pareceres, consenso aprovado, documentação, só a pasta do projeto alterada, declarado igual ao git, nada publicado antes do H2) e calcula `fiel` | Relatório "fiel" com instrução crítica descumprida |

A regra geral da fábrica: **o que pode ser calculado ou executado não fica na palavra do modelo**. O modelo
interpreta, escreve e julga; o código confere o que é fato.

### 2.2 Agent Card e skills

Cada agente declara um `CartaoAgente` ([cartao.py](../fabrica_agentica/agentes/base/cartao.py)) com:

- `nome`: o `graph_id` no `langgraph.json` e o autor das escritas no quadro;
- `titulo` e `descricao`;
- `skills`: cada uma com id, nome, descrição e `atende`, as capacidades que ela reivindica, em pares
  `ação:recurso`;
- `secao_quadro`: a seção que o agente escreve;
- `papel_modelo`: `agente` ou `auxiliar` (seção 2.9).

Só as skills do Tech Lead reivindicam capacidades. `atender_demanda` atende `implementar:funcionalidade` e
`corrigir:funcionalidade`; `atender_consulta` atende os pares de consulta e verificação. As skills dos especialistas
ficam com `atende` vazio, porque quem as aciona é o controlador do quadro, nunca a mensagem da pessoa.

No Agent Server, cada agente é um *assistant* e publica o Agent Card nativo em
`/.well-known/agent-card.json?assistant_id=...`. O card nativo traz uma única skill por assistant. Por isso,
[`scripts/registrar_agentes.py`](../scripts/registrar_agentes.py) grava nome, descrição e as skills da fábrica em
`metadata.fabrica` de cada assistant. O `AgentTool` (seção 5) gera o esquema de entrada a partir do card, com o campo
`skill` restrito às skills publicadas.

### 2.3 O contrato entre agentes

Toda delegação usa o mesmo par de tipos ([contrato.py](../fabrica_agentica/agentes/base/contrato.py)), qualquer que
seja o transporte.

**Ida: `TarefaA2A`.**

| Campo | Conteúdo |
|---|---|
| `demanda_id` | O id da demanda na fábrica |
| `skill` | A skill do Agent Card que está sendo acionada |
| `entradas` | A fatia do quadro que o contrato de leitura do agente permite, mais parâmetros como a `iteracao` |
| `limite_iteracoes` | Máximo de rodadas de ferramentas (padrão 12) |
| `tentativa` e `contingencia` | Preenchidos pelo watchdog (seção 2.6) |

**Volta: `RespostaAgente`.**

| Campo | Conteúdo |
|---|---|
| `estado` | `completed`, `input-required` ou `failed`, os estados do A2A |
| `artefato` | O JSON entregue, quando `completed` |
| `pergunta` e `pedido` | O que o agente precisa saber, quando `input-required` |
| `context_id` e `task_id` | A conversa e a tarefa no A2A |
| `duracao_s`, `tokens`, `tokens_estimados` | O custo da chamada |
| `transporte` e `tentativas` | Por onde a chamada foi e o histórico do watchdog |

O `contextId` do A2A é um `uuid5` estável de `ai-software-factory/<demanda>/<agente>`. Ele vira o `thread_id` do
especialista: cada agente tem **uma thread por demanda**, que é a memória privada dele naquela demanda. A partir da
2ª tentativa do watchdog, o sufixo `/tentativa-N` gera uma thread nova, e o que a tentativa abandonada ainda escrever
não se mistura à nova.

### 2.4 O quadro compartilhado (Blackboard)

O quadro (`QuadroFabrica`, em [estado.py](../fabrica_agentica/grafo/estado.py)) é a memória de trabalho compartilhada
da demanda. É uma chave do estado do Tech Lead com um *reducer* próprio, `escrever_no_quadro`.

| Seção | Quem escreve (único dono) | Quem recebe na tarefa |
|---|---|---|
| `demanda` | Tech Lead | Requisitos, Arquiteto, Estimador, Gerador, Segurança, Auditor, Entrega |
| `triagem` | Tech Lead | Requisitos |
| `especificacao` | Requisitos | Arquiteto, Estimador, Gerador, Revisor, QA, Documentação, Auditor, Entrega |
| `arquitetura` | Arquiteto | Estimador, Gerador, Revisor, Documentação |
| `estimativa` | Estimador | Entrega |
| `codigo` | Gerador | Revisor, QA, Segurança, Documentação, Auditor, Entrega |
| `pareceres.revisor`, `.qa`, `.seguranca` | Revisor, QA e Segurança, cada um a sua | Gerador, Auditor |
| `consenso` | Tech Lead (na versão 2, o Líder de Engenharia) | Gerador, Auditor |
| `documentacao` | Documentação | Auditor, Entrega |
| `auditoria` | Avaliador/Auditor | (lida pelo Tech Lead no H2) |
| `aprovacoes` | **a pessoa** (`humano`), só por acréscimo | Gerador, Entrega |
| `entrega` | Entrega | (lida pelo Tech Lead ao consolidar) |
| `custos` | qualquer agente, só por acréscimo | (lida pelo orçamento) |

Como uma escrita acontece, passo a passo:

1. O nó do Tech Lead devolve, na chave `quadro`, uma lista de escritas `{"autor", "secao", "valor"}`.
2. O reducer confere a permissão (`autorizar`). Escrita fora da própria seção levanta `EscritaNaoPermitida`, e o
   passo falha: o estado nunca fica inconsistente.
3. Seções acumulativas (`aprovacoes`, `custos`) recebem o valor no fim da lista. `pareceres.<agente>` grava o
   parecer daquele agente. As demais seções são substituídas.
4. Toda escrita entra em `historico`, com autor e horário. É assim que o sistema sabe, por exemplo, se o último
   consenso é posterior ao último código.
5. Uma demanda nova começa com o marcador `NOVO_QUADRO`, que zera o quadro na mesma atualização em que a seção
   `demanda` é escrita.

**O contrato de leitura** (`LEITURAS`) é a coluna da direita da tabela. `fatia_para(quadro, agente)` devolve só
essas seções, e é só isso que vai na tarefa. O Arquiteto, por exemplo, nunca vê os pareceres. O raciocínio e as
observações de ferramentas de cada especialista não entram no quadro: ficam na thread privada dele.

### 2.5 Os dois transportes: subgrafo local e A2A

O supervisor não sabe onde o especialista roda. Os dois transportes
([transporte.py](../fabrica_agentica/a2a/transporte.py)) têm a mesma interface:

- `enviar(agente, instrucao, tarefa)`;
- `retomar(agente, resposta, context_id, task_id)`.

Os dois devolvem `RespostaAgente`. A escolha é a variável `FABRICA_TRANSPORTE` (`local` ou `a2a`).

**`TransporteLocal`**, usado pelos testes, notebooks, modo demonstração e pela interface quando escolhida a opção
"Subgrafos neste processo":

1. Compila o grafo do especialista com um checkpointer SQLite próprio (`dados/checkpoints_agentes.db`), com
   `thread_id` igual ao `contextId`.
2. Roda o grafo em `stream_mode="updates"` e repassa cada passo interno à interface.
3. Um `interrupt()` do especialista vira `input-required`; a retomada é `Command(resume=...)` na mesma thread.
4. O trace do especialista fica **aninhado** no trace do supervisor, no LangSmith.

**`TransporteA2A`**, quando o especialista está no Agent Server:

1. Descobre o `assistant_id` pelo `graph_id` (`POST /assistants/search`).
2. Envia JSON-RPC para `POST /a2a/{assistant_id}` uma mensagem com duas partes: a `TextPart`, com a instrução, e a
   `DataPart` `{"tarefa": {...}}`, que o Agent Server entrega ao grafo como a chave `tarefa` do estado.
3. Usa `message/send` quando ninguém acompanha, ou `message/stream` (SSE) quando a interface mostra o progresso. No
   segundo caso, os eventos `task`, `status-update` e `artifact-update` são remontados numa tarefa final.
4. No `input-required`, o valor do `interrupt()` chega numa DataPart. A retomada manda `DataPart {"resume": ...}`
   com o **mesmo** `contextId` e `taskId`.
5. No `completed`, o artefato é o JSON da última TextPart. Os tokens são lidos do estado da thread
   (`GET /threads/{contextId}/state`).

Uma pergunta de especialista atravessa o A2A assim:

```mermaid
sequenceDiagram
    participant P as Pessoa
    participant TL as Tech Lead
    participant R as Requisitos (Agent Server, porta 2024)
    TL->>R: message/stream: TextPart (instrução) + DataPart {tarefa}, contextId
    R-->>TL: status input-required: "Para qual projeto é esta demanda?"
    Note over TL: perguntar_usuario chama interrupt()
    TL-->>P: a pergunta, na interface
    P->>TL: "PagaFacil" (Command resume)
    TL->>R: DataPart {resume: "PagaFacil"}, mesmo contextId e taskId
    R-->>TL: completed, artefato JSON
    Note over TL: grava em "especificacao", autor "requisitos"
```

### 2.6 O watchdog

Toda chamada a um agente passa por um `Watchdog` ([watchdog.py](../fabrica_agentica/a2a/watchdog.py)), que embrulha
o transporte com a mesma interface. A variável `FABRICA_WATCHDOG=0` o desliga, só para comparação. Uma chamada
segue estes passos:

1. **Circuito aberto?** Depois de 3 chamadas seguidas que falharam mesmo com as novas tentativas, o circuito do
   agente abre por 5 minutos. Nesse período, a chamada falha na hora, sem gastar tempo nem tokens. Passado o prazo,
   uma chamada de teste fecha o circuito ou o abre de novo.
2. **Prazo da tentativa:**
   - com 5 ou mais medidas do agente, `max(60 s, 1,5 × p95 móvel)` das últimas 50 durações;
   - antes disso, o prazo calibrado na fase 6 (`relatorio/etapa2/fase6_calibracao.json`), ou 600 s sem calibração;
   - para um líder de célula, 2 horas, só como rede de segurança: os membros da célula já têm watchdog próprio.
3. **Execução com prazo:** a chamada roda numa thread com `future.result(timeout=prazo)`. O contexto é copiado, e o
   trace continua aninhado. Estourado o prazo, a tentativa é abandonada e conta como falha.
4. **Classificação da falha:** repetição, formato, tempo, transitória, permanente ou desconhecida. Falha permanente
   (configuração, permissão) não tem nova tentativa.
5. **Nova tentativa adaptativa:** até 3, com espera exponencial (2 s, 4 s, 8 s).
   - O prompt muda conforme a falha anterior: repetição pede concisão; formato pede o esquema exato; tempo pede só
     as chamadas indispensáveis.
   - Falha transitória repete sem mudar o prompt.
   - Cada nova tentativa roda numa thread nova do especialista.
6. **Contingência:** a última tentativa usa a configuração de contingência do modelo, outro modelo ou mais
   penalidade de repetição (seção 2.9).
7. **Escalada adiada:** se todas falharem, o histórico das tentativas volta em `RespostaAgente.tentativas`, e quem
   decide é o supervisor, que leva a falha à pessoa (passo 16 da seção 4).

A retomada de um `input-required` não se repete, porque a resposta da pessoa já foi consumida: ela só ganha prazo.

### 2.7 Ferramentas, MCP e lista de permissão

**Lista de permissão** ([guardrails.py](../fabrica_agentica/grafo/guardrails.py)). O grafo de um especialista **não é
construído** se receber uma ferramenta fora da lista dele. Um erro de código que desse ao Revisor uma ferramenta de
escrita falharia na construção, não em produção.

| Agente | Ferramentas permitidas |
|---|---|
| Requisitos | `buscar_manual_engenharia`, `decompor_demanda` |
| Arquiteto | manual, código do sandbox, leitura do repositório, `consultar_pypi`, `comparar_versoes`, `consultar_vulnerabilidades` |
| Estimador | `calcular_capacidade_sprint`, `consultar_backlog_sql`, `consultar_feriados` |
| Gerador | leitura e **escrita** no workspace da demanda, busca no código do sandbox |
| Revisor | leitura do workspace e do diff, `analisar_lint_workspace`, manual |
| QA | leitura do workspace e do diff, `escrever_teste_qa` (numa pasta privada), `executar_testes_sandbox` |
| Segurança | leitura do workspace e do diff, SAST, segredos, dependências, `classificar_cvss`, manual |
| Documentação | leitura do workspace e do diff, `escrever_documentacao_workspace` (só `.md`) |
| Avaliador/Auditor | `diff_da_branch`, `ler_arquivo_workspace`, manual |
| Entrega | nenhuma: publica e registra pelo código, não por escolha de um modelo |

**MCP** ([servidores.py](../fabrica_agentica/mcp_servidores/servidores.py) e
[cliente.py](../fabrica_agentica/mcp_servidores/cliente.py)). As integrações com sistemas de dados ficam fora dos
agentes, em três servidores FastMCP com transporte stdio:

| Servidor | Ferramentas |
|---|---|
| `backlog` | `consultar_backlog_sql` (só SELECT, com LIMIT forçado), `calcular_capacidade_sprint` (fórmula do MAN-06), `consultar_feriados` |
| `conhecimento` | `buscar_manual_engenharia` e `buscar_codigo_sandbox` (RAG: Supabase com PGVector, ou FAISS) |
| `github` | `buscar_issues_github` |

Com `FABRICA_FERRAMENTAS=mcp`, o cliente abre uma sessão stdio por servidor, uma vez por processo, e cada chamada
síncrona do `ToolNode` é encaminhada ao event loop dessas sessões. Sem a variável, as mesmas ferramentas, com os
mesmos nomes e esquemas, vêm do catálogo local.

Os três servidores só leem. As escritas ficam em três lugares:

- o workspace da demanda, escrito pelo Gerador (código), pelo QA (testes, na pasta privada dele) e pela
  Documentação (`.md`);
- a pasta privada do QA;
- o agente Entrega, para os efeitos fora da fábrica, sempre depois do H2.

### 2.8 Memória

Quatro níveis, cada um com um dono:

| Nível | Onde fica | Quem lê e escreve |
|---|---|---|
| Curto prazo, privada | A thread do especialista naquela demanda (`contextId`), no checkpointer | Só o próprio especialista |
| Trabalho, compartilhada | O quadro da demanda, no estado do Tech Lead | Escrita por dono de seção, leitura pelo contrato `LEITURAS` |
| Conversa | A thread do Tech Lead, no checkpointer da fábrica | O Tech Lead |
| Longo prazo | `Store` do LangGraph em SQLite (`dados/store.db`), aberto pelo mesmo arquivo em todos os processos | Por namespace (tabela a seguir) |

Namespaces do Store ([store.py](../fabrica_agentica/memoria/store.py)):

| Namespace | Conteúdo | Escreve | Lê |
|---|---|---|---|
| `("fabrica", "historico_demandas")` | Uma entrada por demanda encerrada (status, histórias, PR) | Tech Lead, ao consolidar | Tech Lead, na triagem |
| `("fabrica", "adrs")` | ADRs de demandas entregues | Tech Lead | Arquiteto, para manter a coerência |
| `("fabrica", "padroes_time")` | Lições do portão de qualidade (achados que exigiram ajuste) | Tech Lead | Gerador e Revisor, para não repetir o erro |
| `("agentes", <nome>)` | Resumo do que o especialista entregou | O próprio especialista | O próprio especialista |

Toda entrada tem `projeto`, e a leitura filtra por projeto: um agente não recebe memória de outro projeto.

O histórico recebe três técnicas, em lugares diferentes:

- **Filtering:** remoção permanente dos passos intermediários de turnos antigos, com `RemoveMessage`, só no grafo
  ReAct do Tech Lead.
- **Trimming e merging:** aplicados na visão que o modelo recebe, no Tech Lead e em todos os especialistas, por
  `contexto_para_modelo` ([historico.py](../fabrica_agentica/agentes/tech_lead/historico.py)).

### 2.9 Modelos

Os agentes não instanciam modelos diretamente; pedem um papel a `criar_llm(papel)`
([config.py](../fabrica_agentica/config.py)):

- **`agente`:** raciocínio com ferramentas. Usam este papel o Requisitos, o Arquiteto, o Gerador, o Revisor, o QA e
  o Auditor.
- **`auxiliar`:** tarefas curtas e estruturadas. Usam este papel o Estimador, a Segurança, a Documentação, a
  triagem e o Agent Router de entrada.
- **`juiz`:** os avaliadores offline.

O provedor é a variável `LLM_PROVIDER`:

- **`anthropic`:** Sonnet para `agente` e `juiz`, Haiku para `auxiliar`.
- **`ollama`:** `qwen2.5:14b` em todos os papéis, salvo `OLLAMA_MODEL_<PAPEL>`. Usa temperatura 0, janela de 16k,
  limite de 4.096 tokens de saída e timeout de 600 s; o limite de saída e o timeout vieram de um erro de produção
  (F6.8).
- **`demo`:** modelo roteirizado que fala os mesmos protocolos.

A **contingência** (última tentativa do watchdog) troca o modelo ou, no Ollama, sobe a temperatura e a penalidade de
repetição.

---

## 3. Os 13 agentes

| Agente | Skills | Artefato (esquema) | Particularidade |
|---|---|---|---|
| **Tech Lead** | `atender_demanda`, `atender_consulta` | `EntregaFabrica` (saída final da demanda) | Supervisor. Na consulta, roda como subgrafo o Tech Lead ReAct da etapa 1 (12 ferramentas, portão de aprovação na gravação) |
| Requisitos | `especificar_demanda`, `esclarecer_requisito` | `Especificacao`: épico, histórias com critérios Gherkin, pontos Fibonacci, normas e requisitos não funcionais | Pergunta o projeto quando falta (`input-required`) |
| Arquiteto | `propor_solucao`, `registrar_adr` | `DecisaoArquitetura`: ADR no formato do MAN-07 e arquivos a criar ou alterar | Lê o código atual por RAG e as ADRs aceitas do projeto; confere vulnerabilidades na base OSV |
| Estimador | `estimar_esforco`, `sugerir_alocacao` | `Estimativa`: total de pontos, saldo, se cabe na sprint, alocação | Números conferidos contra a ferramenta |
| Gerador | `implementar_spec`, `aplicar_ajustes` | `CodigoGerado`: branch, commit, arquivos (os reais), decisões | O único que altera código, e só no workspace da demanda. Só o PagaFacil tem repositório no sandbox |
| Revisor | `revisar_diff` | `ParecerRevisao`: aprovado, confiança, achados por severidade, lint | Lint como fato |
| QA | `gerar_testes`, `executar_testes` | `ParecerQA`: execução, falhas da suíte, falhas dos testes do QA, critérios sem cobertura | Testes num container Docker sem rede |
| Segurança | `auditar_seguranca` | `ParecerSeguranca`: achados, maior CVSS, veto | Tem veto no consenso |
| Documentação | `documentar_entrega` | `DocumentacaoEntrega`: README, CHANGELOG, título e descrição do PR | Só arquivos `.md` |
| Avaliador/Auditor | `auditar_fidelidade`, `julgar_saida` | `RelatorioFidelidade`: cada instrução com cumprida, evidência e gravidade; `fiel` | Também é o juiz LLM dos datasets de avaliação |
| Entrega | `abrir_pr`, `registrar_backlog` | push, PR, histórias e issues | Sem LLM. Grafo fixo: `verificar_autorizacao` → `publicar_codigo` → `registrar_backlog` → `concluir` |
| Líder de Planejamento | `planejar_demanda` | as escritas dos membros | Versão 2: coordena Requisitos, Arquiteto e Estimador |
| Líder de Engenharia | `entregar_codigo_aprovado` | as escritas dos membros e o consenso | Versão 2: coordena Gerador, Revisor, QA e Segurança, com o laço de qualidade |

O Entrega é determinístico de propósito. Publicar e registrar são os únicos efeitos fora da fábrica e não podem
depender da escolha de um modelo:

- O primeiro nó levanta `EntregaNaoAutorizada` se não houver autorização no H2.
- Com `GITHUB_ESCRITA_REAL=1` (e token), faz o push no GitHub e abre o PR. O token não aparece na linha de comando.
- Sem a variável, publica a branch no espelho local do sandbox e registra um PR simulado em
  `logs/prs_simulados.json`.

---

## 4. Uma demanda do começo ao fim (versão 1)

O grafo do Tech Lead na versão 1 tem 24 nós ([supervisor.py](../fabrica_agentica/agentes/tech_lead/supervisor.py)).
Todos os nós de decisão devolvem `Command(goto=..., update=...)`: a rota e a atualização do estado saem juntas do
mesmo nó.

```mermaid
flowchart TD
    I((início)) --> CL["classificar<br/>(Agent Router)"]
    CL -->|consulta| AC["atender_consulta<br/>(Tech Lead ReAct)"] --> F((fim))
    CL -->|sem capacidade| FE["fora_do_escopo"] --> F
    CL -->|demanda| TR["triagem"]
    TR -->|duplicada| CO["consolidar"]
    TR --> RO{"roteador<br/>(controlador do quadro)"}
    RO --> DE["delegar_especialista"] --> RO
    DE -->|input-required| PU["perguntar_usuario"] --> RO
    DE -->|falhou| EF["escalar_falha"]
    RO --> DQ["despachar_qualidade"] -->|"Send ×3"| PQ["delegar_revisor ‖ delegar_qa ‖ delegar_seguranca"] --> CS["consenso"] --> RO
    RO --> H1{{"aprovar_plano (H1)"}} --> RO
    RO --> H2{{"autorizar_entrega (H2)"}} --> RO
    RO --> EH{{"escalar_humano"}} --> RO
    RO --> OR{{"decidir_orcamento"}} --> RO
    RO -->|concluir| CO --> F
```

### Passo 1. A mensagem chega

A pessoa escreve na página "Fabrica multiagente" da interface ([pages/1_Fabrica_multiagente.py](../pages/1_Fabrica_multiagente.py)).
A interface roda o Tech Lead com um checkpointer SQLite (`dados/checkpoints_fabrica.db`), uma thread por conversa.
A classe `Fabrica` ([fabrica.py](../fabrica_agentica/agentes/tech_lead/fabrica.py)) aplica a política de
**double-texting**:

- mensagem nova enquanto a conversa está ocupada: **enfileirada**, com uma trava por thread que garante a ordem;
- mensagem nova com uma decisão humana pendente: **recusada**, com a explicação, porque um texto solto não pode
  virar aprovação;
- "cancelar": encerra a demanda respondendo à pendência com a recusa correspondente.

No Agent Server, o mesmo papel é do `multitask_strategy` de cada run (reject, enqueue, interrupt, rollback).

### Passo 2. Agent Router de entrada (`classificar`)

O roteador ([agent_router.py](../fabrica_agentica/agentes/tech_lead/agent_router.py)) trabalha em duas etapas:

1. **Extração semântica.** Um LLM com esquema rígido (`IntencaoRoteavel`) traduz a mensagem em:
   - **ação:** implementar, corrigir, consultar, verificar ou conversar;
   - **recurso:** funcionalidade, backlog, sprint, norma, dependência ou conversa;
   - **entidades:** projeto, sprint, pacote, versão, pessoa.

   O projeto citado pelo nome é confirmado por código, sem depender do LLM.
2. **Roteamento pelo grafo de capacidades.** O par (ação, recurso) é procurado no grafo montado a partir do campo
   `atende` das skills nos Agent Cards. Há três destinos possíveis:
   - par de demanda (`implementar` ou `corrigir` + `funcionalidade`): abre uma **demanda nova**, com id próprio e
     quadro novo, e escreve a seção `demanda`;
   - par de consulta: vai para `atender_consulta`, o Tech Lead ReAct da etapa 1, como subgrafo com chaves
     compartilhadas;
   - par sem dono: `fora_do_escopo` recusa sem executar nada e lista as capacidades.

Separar verbo e substantivo corrigiu um erro real. "Quero validar os tokens com a pyjwt 2.8.0" caía na consulta de
dependência pelo assunto. Agora quem decide o destino é a ação, e o recurso só escolhe entre as capacidades dela.

### Passo 3. Triagem de duplicidade

`triagem` procura chamados parecidos antes de gastar com o planejamento:

1. Um modelo auxiliar extrai de 1 a 3 termos curtos.
2. O Tech Lead consulta o histórico de demandas do projeto na memória de longo prazo.
3. Busca issues no GitHub pelo MCP, com uma nova tentativa em falha de rede.
4. Busca no backlog **uma palavra de cada vez**, pelos radicais. A busca com o termo inteiro (`'%pagamento pix%'`)
   não achava nada; era o erro principal da fase 6.
5. Um modelo auxiliar decide, de forma conservadora, se a demanda é **duplicada** (`Triagem`).

Duplicada, a demanda vai direto para `consolidar`. Nova, segue para o roteador.

### Passo 4. O controlador do quadro escolhe quem contribui (`roteador`)

O controlador ([controle.py](../fabrica_agentica/grafo/controle.py)) não usa LLM. Cada passo possível é uma **fonte
de conhecimento**, com quatro atributos:

- o **gatilho**, uma condição sobre o quadro (`executavel` no supervisor);
- as seções que **lê**;
- a seção que **escreve**;
- a **prioridade**, que é a ordem do processo de software e só desempata.

Os passos humanos H1 e H2 também são fontes: escrevem em `aprovacoes`.

Antes de escolher, o roteador confere três condições, nesta ordem:

1. orçamento estourado → `decidir_orcamento`;
2. consenso indeciso, ou "ajustar" no limite de iterações → `escalar_humano`;
3. 16 delegações na demanda → `consolidar`.

Depois disso, cada ciclo tem três etapas:

1. **Seleção:** as fontes com gatilho ativo.
2. **Dependência:** uma fonte elegível espera se lê uma seção que outra elegível vai escrever.
3. **Resolução de conflito:** entre as que sobram, vence a de maior prioridade.

Sem nenhuma elegível, a demanda converge e vai para `consolidar`. Cada decisão fica registrada em `rotas`: quem era
elegível, quem esperou e por quê.

Numa demanda típica do PagaFacil:

| Ciclo | Elegíveis | Quem espera | Escolhida |
|---|---|---|---|
| 1 | Requisitos | — | Requisitos |
| 2 | Arquiteto, Estimador | Estimador espera `arquitetura` | Arquiteto |
| 3 | Estimador | — | Estimador |
| 4 | aprovação do plano | — | H1 |
| 5 | Gerador (iteração 0) | — | Gerador, `implementar_spec` |
| 6 | qualidade | — | fan-out para Revisor, QA e Segurança |
| 7 | Gerador (consenso "ajustar") ou Documentação (consenso "aprovar") | — | conforme o consenso |
| 8 | Avaliador/Auditor | — | Auditor |
| 9 | autorização da entrega | — | H2 |
| 10 | Entrega | — | Entrega |
| 11 | nenhuma | — | concluir |

### Passo 5. A delegação (`delegar_<agente>`)

Os nós de delegação seguem o mesmo roteiro:

1. Escolhe a skill. O Gerador recebe `implementar_spec` na iteração 0 e `aplicar_ajustes` depois.
2. Monta as `entradas` com `fatia_para(quadro, agente)`, mais a `iteracao` para o Gerador e a qualidade.
3. Cria a `TarefaA2A` e a instrução em texto: "Skill X. Demanda: ...".
4. Envia pelo transporte, já embrulhado pelo watchdog. Os eventos internos do especialista sobem pelo stream
   `custom` do supervisor (`get_stream_writer`), e a interface os mostra com "↳".
5. Aplica a resposta (`_aplicar_resposta`), que sempre grava uma linha em `custos` (tempo, tokens, tentativas) e
   segue um de três caminhos:
   - `completed`: grava o artefato na seção do agente, com ele como autor, e volta ao roteador;
   - `input-required`: guarda a pendência e vai para `perguntar_usuario`;
   - `failed`: vai para `escalar_falha`.

### Passo 6. Planejamento: Requisitos, Arquiteto e Estimador

O planejamento é sequencial porque cada artefato depende do anterior.

- O **Requisitos** recebe `demanda` e `triagem`.
  - Sem projeto, pausa com `input-required`. O Tech Lead pergunta à pessoa em `perguntar_usuario` e retoma o
    Requisitos na mesma tarefa, como no diagrama da seção 2.5.
  - Com o projeto, consulta o manual e decompõe a demanda em épico, histórias, critérios e normas.
- O **Arquiteto** recebe `demanda` e `especificacao`.
  - Lê o código atual (RAG e leitura do repositório) e as ADRs já aceitas do projeto.
  - Escreve a ADR, e a conferência de dependências corrige o que for vulnerável.
- O **Estimador** espera a arquitetura (ciclo 2 da tabela). Calcula a capacidade da sprint pela ferramenta, descontando
  feriados e ausências, compara com os pontos e sugere a alocação.

### Passo 7. H1: aprovação do plano

`aprovar_plano` chama `interrupt()` com o plano resumido: projeto, épico, histórias e pontos, título da ADR,
estimativa e alocações. O grafo pausa, com o estado salvo no checkpoint, até a pessoa responder.

| Resposta | Efeito |
|---|---|
| `aprovar` | Segue para o Gerador |
| `editar` | Segue para o Gerador. As edições e observações ficam em `aprovacoes`, que o Gerador lê e deve respeitar |
| `rejeitar`, ou qualquer resposta fora das opções | Encerra sem código (`plano_rejeitado`) |

A decisão é gravada em `aprovacoes` com autor `humano` e o nome do responsável.

### Passo 8. Gerador

1. `preparar_workspace` cria o workspace da demanda (`workspaces/<demanda>`), clonado do espelho local do sandbox, e
   a branch de trabalho.
2. O ciclo ReAct lê e escreve arquivos só dentro do workspace, fora de `.git/`. Nas demandas seguintes do projeto, a
   tarefa traz as lições do portão de qualidade.
3. `commitar` faz o commit e substitui a lista declarada pelo diff real.

Para projetos sem repositório no sandbox (Portal e AppCampo), o gatilho do Gerador nunca fica ativo:

- a demanda vai do H1 para o Auditor, que audita o plano;
- o Entrega só registra o backlog.

### Passo 9. Qualidade em paralelo e consenso

`despachar_qualidade` faz o **fan-out** com `Send`: três cópias do estado, marcadas `paralelo=True`, vão para
`delegar_revisor`, `delegar_qa` e `delegar_seguranca`, que rodam no mesmo *superstep*.

- O Revisor lê especificação, arquitetura e código.
- O QA lê especificação e código, escreve testes para critérios sem cobertura e executa tudo num container sem rede.
- A Segurança lê demanda e código e roda SAST, segredos e dependências.

Cada ramo grava o seu parecer e vai para `consenso`, que é o **fan-in**: roda uma vez, com os três pareceres da
iteração atual ([consenso.py](../fabrica_agentica/grafo/consenso.py)). A decisão tem duas camadas:

1. **Portões objetivos, que não se votam:** erro de lint, suíte que não executou, teste da suíte falhando, veto da
   Segurança. Qualquer um deles → `ajustar`.
2. **Votação ponderada:** `placar = Σ peso × confiança × voto`, com voto +1 (aprova) ou −1 (reprova).
   - Pesos: QA 0,40 (evidência executada), Revisor 0,35 (julgamento qualitativo), Segurança 0,25 (o que as
     ferramentas não pegam).
   - `placar ≥ +0,20` → **aprovar**; `≤ −0,20` → **ajustar**; entre os dois → **indeciso**, e a pessoa decide.
   - Parecer ausente também dá indeciso: não se aprova com voto faltando.

Exemplo: QA aprova com confiança 0,9, Revisor reprova com 0,8 e Segurança aprova com 0,7. O placar é
`0,40 × 0,9 − 0,35 × 0,8 + 0,25 × 0,7 = 0,36 − 0,28 + 0,175 = 0,255`, e o código é aprovado. Se um teste da suíte
falhasse, o resultado seria "ajustar" qualquer que fosse o placar.

O consenso fica no quadro, e cada rodada fica em `revisoes`, com os votos e confianças. Esse registro é o insumo da
calibração dos pesos. Rodada não aprovada gera **lições**, que vão para a memória de longo prazo do projeto.

### Passo 10. Laço de reflexão e escalonamento

Com "ajustar", o gatilho do Gerador volta a ficar ativo, agora com `aplicar_ajustes`.

- A crítica vai em dois lugares: na `DataPart` (pareceres e consenso) e **no texto da instrução**
  (`achados_para_instrucao`), com os achados ordenados por gravidade e os testes do QA que revelam o defeito. O texto
  foi acrescentado depois de um achado da fase 3: o modelo do Gerador não achava o parecer aninhado no JSON.
- O laço tem limite de 3 iterações.
- Com consenso indeciso, ou com "ajustar" no limite, `escalar_humano` pergunta à pessoa:
  - `aceitar` segue para a documentação com ressalvas;
  - `mais_uma_iteracao` amplia o limite em 1;
  - `encerrar` termina a demanda.

### Passo 11. Documentação

Com o código aprovado (ou aceito com ressalvas), a Documentação atualiza README e CHANGELOG do serviço, escreve o
título e a descrição do PR e faz o commit dos `.md` na mesma branch.

### Passo 12. Auditoria de fidelidade

O **Avaliador/Auditor** recebe demanda, especificação, código, pareceres, consenso e documentação. Ele confere,
instrução por instrução, se a entrega respeita o que foi pedido. Cada instrução sai com cumprida (sim, não ou sem
evidência), evidência e gravidade.

O pós-entrega acrescenta as instruções de processo, conferidas sem LLM, e calcula o veredito: a auditoria é `fiel`
se nenhuma instrução crítica foi descumprida.

### Passo 13. H2: autorização da entrega

`autorizar_entrega` chama `interrupt()` com:

- as ações que serão executadas;
- o resultado da auditoria, com as instruções descumpridas e as sem evidência;
- branch, arquivos e título do PR;
- o consenso.

Três regras protegem esse ponto:

- Resposta fora de `autorizar` ou `rejeitar` vale como rejeição.
- **Autorizar contra uma auditoria não fiel exige justificativa**; sem ela, a autorização vira rejeição. A regra
  surgiu depois que uma execução real autorizou uma entrega com auditoria não fiel, o risco do "carimbo".
- A autorização vale para **aquela** auditoria (campo `auditoria_n`). Uma auditoria nova exige autorização nova.

### Passo 14. Entrega

O Entrega publica a branch e abre o PR, real ou simulado, e registra as histórias no backlog, com issues. Se o
Gerador não produziu commit, o PR não é aberto: um PR só com documentação descreveria algo que não existe.

### Passo 15. Consolidação

`consolidar` compõe a resposta **sem LLM**, só com o que está no quadro:

- triagem, especificação, ADR, estimativa;
- código, rodadas de qualidade;
- documentação, auditoria, decisões humanas;
- entrega e custo.

Produz também a saída estruturada `EntregaFabrica`. O status é um de: `entregue`, `plano_rejeitado`,
`entrega_rejeitada`, `orcamento_esgotado`, `encerrada`, `duplicada` ou `falhou`. Por fim, grava na memória de longo
prazo o histórico da demanda, a ADR (se entregue) e as lições.

### Passo 16. As saídas laterais

- **Orçamento:** tokens e tempo somados de todos os agentes, com padrão de 600 mil tokens e 3.600 s por demanda
  ([orcamento.py](../fabrica_agentica/grafo/orcamento.py)). Estourou, a demanda para em `decidir_orcamento`, e a
  pessoa escolhe `ampliar`, que dobra o limite até cobrir o gasto, ou `encerrar`. Nenhum agente amplia o próprio
  orçamento.
- **Falha de agente:** depois de esgotadas as tentativas do watchdog, `escalar_falha` mostra o agente, o erro e as
  tentativas. A pessoa escolhe:
  - `tentar_de_novo`: novas tentativas em threads novas, com a numeração continuando em `1 + 10 × rodadas`;
  - `encerrar`.
- **Cancelamento:** "cancelar" responde à pendência com a recusa e leva a `consolidar`.

### Streaming e observabilidade durante o fluxo

- Cada passo do supervisor vira um evento legível (`evento_do_supervisor`), transmitido com `stream_mode` `updates`
  e `custom`.
- Os passos internos dos especialistas chegam pelo mesmo stream: pelo `stream` do subgrafo, no transporte local, ou
  pelos eventos SSE do `message/stream`, no A2A.
- No LangSmith ([rastreio.py](../fabrica_agentica/observabilidade/rastreio.py)), toda execução leva a tag
  `agente:<nome>` e os metadados `demanda_id`, `skill` e `a2a_context_id`.
- No transporte local, a demanda inteira fica num trace só, com os especialistas aninhados. No A2A, cada tarefa é um
  trace raiz no servidor dos especialistas, com `thread_id = contextId`. Como o `contextId` deriva da demanda, os
  traces de uma demanda se acham só pelo id dela.

---

## 5. A versão hierárquica (versão 2)

### Por que existe

O diagnóstico da fase 7 (F7.4) mostrou que a sobrecarga do Tech Lead na versão 1 não era de contexto. Ele tinha o
menor prompt do sistema, graças ao quadro. A sobrecarga era de **responsabilidade**: triagem, roteamento, laço de
qualidade, consenso, quatro pontos humanos e consolidação num só agente, o "agente Deus" do livro *Agentic
Architectural Patterns*. A versão 2 aplica a **Árvore de Supervisão** do mesmo livro:

- o Tech Lead passa de 10 subordinados e 24 nós para **5 subordinados e 16 nós**;
- o laço de qualidade vai para quem o entende, a célula de Engenharia.

```mermaid
flowchart TD
    TL["Tech Lead<br/>(Agent Router, triagem, H1, H2, orçamento, consolidação)"]
    TL --> LP["Líder de Planejamento"]
    TL --> LE["Líder de Engenharia"]
    TL --> DOC["Documentação"]
    TL --> AUD["Avaliador/Auditor"]
    TL --> ENT["Entrega"]
    LP --> REQ["Requisitos"]
    LP --> ARQ["Arquiteto"]
    LP --> EST["Estimador"]
    LE --> GER["Gerador"]
    LE --> REV["Revisor"]
    LE --> QA["QA"]
    LE --> SEG["Segurança"]
```

Cada seta é uma chamada por `AgentTool`, com watchdog.

### O `AgentTool`

O `AgentTool` ([agent_tool.py](../fabrica_agentica/agentes/base/agent_tool.py)) embrulha um agente da fábrica como
ferramenta LangChain. É o padrão de subagentes que a LangChain recomenda depois de descontinuar o
`langgraph-supervisor`.

- **Nome e descrição** vêm do Agent Card.
- **Esquema de entrada** gerado do card: `demanda_id`, `skill` restrita às skills publicadas (um `Literal`),
  `instrucao` e `entradas`. Pedir uma skill que o card não publica é erro.
- **Transporte com watchdog:** o mesmo AgentTool chama o agente como subgrafo local ou por A2A.
- `chamar(...)` devolve a `RespostaAgente` completa, para quem coordena por um grafo. `invoke({...})`, a interface
  de ferramenta, devolve o JSON, para um agente que chame ferramentas.

### Passo a passo de uma demanda na versão 2

1. **Entrada igual à da versão 1:** Agent Router e triagem.
2. **Controlador com 7 fontes** (`FONTES_HIERARQUICAS`): Líder de Planejamento, H1, Líder de Engenharia,
   Documentação, Auditor, H2 e Entrega. Cada célula entra uma vez por demanda.
3. **Delegação por AgentTool** (`_no_delegar_por_agent_tool`): mesma fatia do quadro e mesma instrução; ao Líder de
   Engenharia vai também o limite de iterações.
4. **Dentro da célula** ([coordenador.py](../fabrica_agentica/agentes/base/coordenador.py)):
   1. `receber_tarefa` monta um **sub-quadro** com as seções recebidas, cada uma reescrita com o dono original como
      autor. As permissões do sub-quadro são as mesmas do quadro principal.
   2. O `controlador` usa a mesma função `selecionar` da versão 1, com as fontes da célula. No planejamento, o
      Estimador continua esperando o Arquiteto.
   3. Os membros são chamados por AgentTool, com watchdog próprio.
   4. Na Engenharia, a qualidade é o mesmo fan-out com `Send` e o mesmo consenso ponderado, agora calculado na
      célula. Por isso a seção `consenso` aceita dois donos: o Tech Lead e o Líder de Engenharia.
5. **Perguntas sobem dois níveis**, e a resposta desce pelo mesmo caminho:

   ```mermaid
   sequenceDiagram
       participant P as Pessoa
       participant TL as Tech Lead
       participant LP as Líder de Planejamento
       participant R as Requisitos
       LP->>R: AgentTool.chamar(especificar_demanda)
       R-->>LP: input-required ("qual projeto?")
       Note over LP: perguntar: interrupt() → o líder também fica input-required
       LP-->>TL: input-required, com o pedido do membro
       Note over TL: perguntar_usuario: interrupt()
       TL-->>P: a pergunta
       P->>TL: resposta
       TL->>LP: retomar(resposta)
       LP->>R: retomar(resposta)
       R-->>LP: completed (especificação)
       LP-->>TL: completed (escritas da célula)
   ```

   O escalonamento do laço de qualidade (aceitar, mais uma iteração, encerrar) percorre o mesmo caminho: sobe da
   Engenharia ao Tech Lead e à pessoa, e a resposta volta à célula.
6. **O líder não grava no quadro do Tech Lead.** Ele devolve:
   - as `escritas` que os membros fizeram;
   - os custos de cada membro;
   - a trajetória da célula, as rodadas de qualidade e os escalonamentos;
   - em caso de falha, a `falha` junto com o que já ficou pronto.

   O Tech Lead aplica as escritas pelo próprio reducer, que confere a permissão de cada uma: a autoria de cada seção
   continua sendo do especialista. A entrada de custo do líder é marcada `coordenador` e não entra na soma do
   orçamento, para não contar o mesmo gasto duas vezes.
7. **Falha contida na célula:**
   - se um membro falha mesmo com o watchdog, a célula entrega o que ficou pronto e a falha sobe;
   - o Tech Lead leva a falha à pessoa;
   - "tentar de novo" chama a célula outra vez, já com as seções prontas, e ela continua de onde parou.
8. **Prazos:** o watchdog dá ao líder 2 horas, só como rede de segurança; os membros têm os próprios prazos.

---

## 6. Implantação: processos, servidores e dados

| Processo | Configuração | Papel |
|---|---|---|
| Interface Streamlit | `app.py` e `pages/1_Fabrica_multiagente.py` | Roda o Tech Lead no próprio processo, com checkpointer e double-texting. Os especialistas rodam no mesmo processo ou por A2A |
| Agent Server dos especialistas, `:2024` | [servidores/especialistas/langgraph.json](../servidores/especialistas/langgraph.json) | Os 10 especialistas, cada um um assistant com Agent Card e endpoint A2A |
| Agent Server do supervisor, `:2025` | [servidores/supervisor/langgraph.json](../servidores/supervisor/langgraph.json) | `tech_lead` e `tech_lead_hierarquico`, chamados pelo SDK (assistants, threads, runs). Com `FABRICA_TRANSPORTE=a2a`, delega ao `:2024` |
| Agent Server dos coordenadores, `:2026` | [servidores/coordenadores/langgraph.json](../servidores/coordenadores/langgraph.json) | Os dois líderes de célula. Ficam num servidor próprio porque uma run do `langgraph dev` não espera outra do mesmo servidor |
| Agent Server de demonstração | [servidores/demonstracao](../servidores/demonstracao/langgraph.json) e `scripts/servidor_demonstracao.py` | Os especialistas em modo demonstração, sem `.env` |
| Servidores MCP | subprocessos stdio | Abertos por cada processo que usa ferramentas, com `FABRICA_FERRAMENTAS=mcp` |
| Ollama, `:11434` | `LLM_PROVIDER=ollama` | O Qwen 2.5 14B local |
| Supabase local | [supabase/migrations](../supabase/migrations) e `RAG_BACKEND=supabase` | Postgres com PGVector: manual e código do sandbox, com RLS (o papel `anon` só lê) |
| Docker | `FABRICA_SANDBOX=docker` | Testes do QA em duas fases (detalhes a seguir) |
| LangSmith | `LANGSMITH_*` no `.env` | Traces, dataset, avaliadores, experimentos e fila de anotação |

O sandbox Docker do QA roda em duas fases:

1. instalação das dependências num volume, com rede;
2. execução dos testes em `python:3.12-slim` **sem rede**, com 1 GB, 1 CPU, código só para leitura e timeout.

O `langgraph.json` da raiz publica os 14 grafos num servidor só, como alternativa para quem quiser um único processo.

Os dados ficam em:

| Dado | Local |
|---|---|
| Backlog do time | `dados/backlog.db`. Lido pelo SQL só de leitura; escrito só pelo Entrega, depois do H2 |
| Memória de longo prazo | `dados/store.db`, o mesmo arquivo para todos os processos |
| Checkpoints | `dados/checkpoints_fabrica.db` (conversas da interface), `dados/checkpoints_agentes.db` (especialistas no transporte local) e `dados/checkpoints_tech_lead.db` (Tech Lead da etapa 1). No Agent Server, o checkpointer é o do próprio servidor |
| Código | `workspaces/<demanda>` (workspace e branch de cada demanda), `workspaces/<demanda>__qa` (testes privados do QA) e `workspaces/_origem/` (espelho do sandbox, criado da semente `dados/sandbox/fabrica-agentica-sandbox.bundle`) |
| PRs simulados | `logs/prs_simulados.json`, quando a escrita real no GitHub está desligada |

Para subir a versão 1 por A2A, a ordem é:

1. Agent Server dos especialistas;
2. `scripts/registrar_agentes.py`, que publica as skills nos Agent Cards;
3. a interface, com o transporte "A2A (Agent Server)".

Os comandos estão na seção "Preparação" do [roteiro do vídeo de 10 minutos](roteiro-video-10min.md#preparação). A
versão 2 acrescenta o servidor dos coordenadores ([fase 7, F7.5](fase7-redesenho-pattern-first.md#verificação)).

---

## 7. Por que esta arquitetura

As principais escolhas e o que foi descartado:

| Escolha | Alternativa descartada | Motivo |
|---|---|---|
| Supervisor, com o processo em ordem | Swarm e Contract-Net | O processo de software exige ordem e trilha de auditoria; cada capacidade tem um único dono, então não há leilão a fazer |
| Quadro com um dono por seção | Estado compartilhado livre | Autoria rastreável e guardrail contra estado inconsistente: a escrita indevida falha na hora |
| Controlador do quadro, sem LLM, no meio do fluxo | O "Agent Router" da versão 1, em que um LLM escolhia o próximo passo | Nas 69 decisões medidas, o LLM escolheu sempre a ordem padrão, a cerca de 1.420 tokens e 7 a 8 s cada. O controlador decide igual, explica cada decisão e reduziu a parte do Tech Lead de 8,2 mil para 2,5 mil tokens por demanda |
| LLM só na entrada do roteamento, restrito pelo grafo de capacidades | Classificador de intenções que misturavam verbo e assunto | O par (ação, recurso) só vai para quem o reivindica; sem dono, é recusado. 52 de 52 mensagens no caminho certo |
| Consenso ponderado só na qualidade | Votação em todo o fluxo | Só ali há divergência real entre agentes; os portões objetivos tiram da votação o que é fato |
| Conferência em código depois de cada afirmação do modelo | Confiar no prompt | Os casos de decepção (saldo inventado, arquivos fantasmas, versão vulnerável dada como segura, nota contra a própria justificativa) só foram contidos por código |
| Efeito colateral só depois do H2 | Autonomia total | O limite está no que sai da fábrica, não no raciocínio: tudo o que a fábrica faz sozinha é descartável |
| Watchdog com escalada adiada | Timeout fixo | Prazo pelo comportamento de cada agente; nova tentativa que muda o prompt conforme a falha; a pessoa só decide quando a máquina esgotou as opções. Recuperou as 2 demandas que teriam caído na avaliação |
| Versão 2 hierárquica | Manter o "agente Deus" | O Tech Lead fica com o que é de coordenação, e a falha de um membro é tratada na célula |
| LangGraph | CrewAI (comparado com medição) | O CrewAI gastou cerca de metade dos tokens na célula de qualidade. O LangGraph ficou pelos pontos humanos com checkpoint que atravessa três servidores, pela autoria no quadro e pela rastreabilidade (o defeito das 18 execuções só apareceu no LangSmith) |

---

## 8. Mapa conceito → arquivo

| Conceito | Arquivo |
|---|---|
| Grafo do supervisor (versões 1 e 2), nós, H1, H2, consenso, consolidação | [agentes/tech_lead/supervisor.py](../fabrica_agentica/agentes/tech_lead/supervisor.py) |
| Agent Router de entrada e grafo de capacidades | [agentes/tech_lead/agent_router.py](../fabrica_agentica/agentes/tech_lead/agent_router.py) |
| Busca de duplicidade no backlog | [agentes/tech_lead/triagem.py](../fabrica_agentica/agentes/tech_lead/triagem.py) |
| Tech Lead ReAct (consulta) e histórico | [agentes/tech_lead/grafo.py](../fabrica_agentica/agentes/tech_lead/grafo.py), [historico.py](../fabrica_agentica/agentes/tech_lead/historico.py) |
| Double-texting e uso local da fábrica | [agentes/tech_lead/fabrica.py](../fabrica_agentica/agentes/tech_lead/fabrica.py) |
| Grafo genérico de especialista | [agentes/base/especialista.py](../fabrica_agentica/agentes/base/especialista.py) |
| Agent Card e skills | [agentes/base/cartao.py](../fabrica_agentica/agentes/base/cartao.py) |
| Contrato `TarefaA2A` / `RespostaAgente` | [agentes/base/contrato.py](../fabrica_agentica/agentes/base/contrato.py) |
| `AgentTool` | [agentes/base/agent_tool.py](../fabrica_agentica/agentes/base/agent_tool.py) |
| Coordenador de célula e os dois líderes | [agentes/base/coordenador.py](../fabrica_agentica/agentes/base/coordenador.py), [lider_planejamento](../fabrica_agentica/agentes/lider_planejamento/agente.py), [lider_engenharia](../fabrica_agentica/agentes/lider_engenharia/agente.py) |
| Cada especialista | `fabrica_agentica/agentes/<nome>/agente.py` |
| Quadro, permissões e contrato de leitura | [grafo/estado.py](../fabrica_agentica/grafo/estado.py) |
| Controlador do Blackboard | [grafo/controle.py](../fabrica_agentica/grafo/controle.py) |
| Consenso ponderado | [grafo/consenso.py](../fabrica_agentica/grafo/consenso.py) |
| Lista de permissão de ferramentas | [grafo/guardrails.py](../fabrica_agentica/grafo/guardrails.py) |
| Orçamento por demanda | [grafo/orcamento.py](../fabrica_agentica/grafo/orcamento.py) |
| Transportes local e A2A | [a2a/transporte.py](../fabrica_agentica/a2a/transporte.py) |
| Watchdog | [a2a/watchdog.py](../fabrica_agentica/a2a/watchdog.py) |
| Servidores e cliente MCP | [mcp_servidores/](../fabrica_agentica/mcp_servidores/) |
| Memória de longo prazo (Store) | [memoria/store.py](../fabrica_agentica/memoria/store.py) |
| Sandbox dos testes | [sandbox/executor.py](../fabrica_agentica/sandbox/executor.py) |
| Workspace, espelho e git | [ferramentas/repositorio.py](../fabrica_agentica/ferramentas/repositorio.py) |
| Tracing por agente | [observabilidade/rastreio.py](../fabrica_agentica/observabilidade/rastreio.py) |
| Modelos por papel e contingência | [config.py](../fabrica_agentica/config.py) |
| Agent Servers | [langgraph.json](../langgraph.json) e [servidores/](../servidores/) |
