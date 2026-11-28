---
title: "AI Software Factory: uma fábrica de software multiagente com LangGraph"
subtitle: "Projeto de Disciplina — Arquiteturas Multiagentes com LangGraph · MBA em Engenharia de IA (Infnet)"
author: "Adriano Carvalho"
date: "Dezembro de 2026"
---

# Resumo

O Tech Lead Agêntico da disciplina anterior, um agente único que transformava demandas em planos de trabalho, foi
reescrito como grafo de estado e tornou-se o **supervisor de uma fábrica de software com 13 agentes**. Uma demanda em
linguagem natural passa por especificação, arquitetura, estimativa, aprovação humana do plano, geração de código numa
branch, revisão, testes num sandbox sem rede e segurança em paralelo com consenso ponderado, documentação, auditoria de
fidelidade e autorização humana da entrega, até o pull request no repositório sandbox. Os agentes conversam por A2A, as
ferramentas ficam em servidores MCP, o sistema roda no Agent Server do LangGraph, o RAG está no Supabase com PGVector e
tudo é rastreado no LangSmith.

| Resultado | Valor |
|---|---|
| Agentes | Tech Lead (supervisor), 10 especialistas e 2 líderes de célula (versão hierárquica) |
| Avaliação | dataset de 21 casos, 12 avaliadores em 3 granularidades, Qwen 2.5 14B local como sistema e como juiz |
| Multiagente, fase 7 × agente único | aderência 0,90 × 0,67 (juiz corrigido); duplicidade 4/5 × 3/5; planos 15/15 × 12/15; capacidade exata 1,00 × 0,86; CVE 2/2 × 2/2; custo 2,9 vezes os tokens |
| Erros reais diagnosticados e corrigidos | 8 na produção e na avaliação (fase 6), mais 5 achados nas fases 7 e 8, todos com teste de regressão |
| Redesenho pattern-first | 17 mecanismos auditados; roteamento reconstruído (Agent Router com grafo de capacidades e controlador do Blackboard); watchdog; hierarquia com `AgentTool`; célula de qualidade também em CrewAI |
| Testes | 181 testes automatizados em modo demonstração, sem custo (180 passam; 1 é opcional, com Docker) |

O código, os notebooks de evidência (06 a 10), os documentos de cada fase e as medições estão no repositório. Sem chave
de API, tudo roda em modo demonstração.

# 1. O domínio e a decomposição multiagente

## 1.1 O domínio

A NovaForja Software (empresa **fictícia**) mantém três produtos: Portal, PagaFacil e AppCampo. Demandas chegam vagas
("quero estornar pagamentos no PagaFacil") e precisam virar trabalho planejado, código revisado e entrega rastreável,
respeitando a capacidade do time e o Manual de Engenharia (MAN-01 a MAN-07). O código da fábrica atua sobre um
repositório sandbox real (`fabrica-agentica-sandbox`, com o serviço PagaFacil em FastAPI).

Na etapa 1, o Tech Lead Agêntico planejava a demanda sozinho (backlog, capacidade, normas, bibliotecas, GitHub) e
registrava o plano depois da aprovação humana. Ele não escrevia código. A etapa 2 leva o mesmo domínio até o código e
o PR.

## 1.2 Por que vários agentes, e onde a separação compensa

A tarefa se decompõe em papéis que existem num time de software: quem especifica, quem projeta, quem estima, quem
escreve o código, quem revisa, quem testa, quem audita a segurança, quem documenta e quem entrega. A separação vale
onde há **verificação independente**: quem gera o código não é quem diz se os testes passam, e quem declara os
arquivos alterados não é quem confere o `git diff`. A avaliação mediu o custo dessa separação: no planejamento, o
multiagente gasta cerca de 2,8 vezes os tokens do agente único. Com o juiz corrigido (seção 3.4), ele entrega planos
mais aderentes à demanda (0,87 na fase 6 e 0,90 na fase 7, contra 0,67), e o redesenho da fase 7 o fez passar o agente
único também em duplicidade, planos completos e capacidade (seção 3.3).

## 1.3 Os agentes

| Agente | Papel | Escreve no quadro |
|---|---|---|
| **Tech Lead** (supervisor) | Agent Router na entrada, triagem de duplicidade, controle do quadro, delegação, H1, H2, orçamento, composição da resposta | `demanda`, `triagem` |
| Requisitos | épico, histórias com critérios Gherkin, normas; pergunta o projeto quando falta | `especificacao` |
| Arquiteto | ADR no formato do MAN-07, com RAG do código e conferência de vulnerabilidades | `arquitetura` |
| Estimador | capacidade da sprint (MAN-06) e alocação, conferidas contra a ferramenta | `estimativa` |
| Gerador | código numa branch de trabalho do sandbox | `codigo` |
| Revisor | parecer sobre o diff, com o lint (ruff) como fato | `pareceres.revisor` |
| QA / Testes | testes extras e execução da suíte num container sem rede | `pareceres.qa` |
| Segurança | SAST (bandit), segredos e dependências (OSV), com veto | `pareceres.seguranca` |
| Documentação | README, CHANGELOG e texto do PR | `documentacao` |
| Avaliador / Auditor | fidelidade às instruções antes do H2; juiz dos avaliadores offline | `auditoria` |
| Entrega | push, PR, backlog e issues, só depois do H2 | `entrega` |
| Líder de Planejamento, Líder de Engenharia | coordenadores de célula da versão hierárquica (fase 7) | as escritas dos membros |

Cada agente é um `StateGraph` próprio, publicado como *assistant* no Agent Server, com Agent Card e endpoint A2A, e tem
memória privada: a thread do especialista naquela demanda (`contextId` do A2A).

## 1.4 Topologia e implantação

A **versão 1** é um supervisor com workflow híbrido: sequencial no planejamento, reflexão entre o Gerador e a
qualidade, e paralelo na qualidade (figura 1). A **versão 2**, da fase 7, é hierárquica: o Tech Lead coordena 5
subordinados por `AgentTool`, dois deles líderes de célula (figura 2).

![Figura 1. Fluxo de uma demanda na versão 1. Os losangos laranja são os pontos de decisão humana.](figuras/fluxo_v1.svg)

![Figura 2. Versão 2: Árvore de Supervisão com `AgentTool`. O watchdog envolve toda chamada.](figuras/hierarquia_v2.svg)

| Camada | Implementação |
|---|---|
| Agentes | LangGraph 1.2; cada agente é um assistant no Agent Server (`langgraph dev`), em servidores separados: especialistas (`:2024`), supervisor (`:2025`) e coordenadores (`:2026`) |
| Agente ↔ agente | A2A nativo do Agent Server: Agent Card, `message/send` e `message/stream`, `input-required` e retomada |
| Agente ↔ ferramenta | MCP (FastMCP): servidores `backlog`, `github` e `conhecimento`, só de leitura |
| Conhecimento | Supabase local com PGVector: manual (42 trechos) e código do sandbox (31 trechos), com RLS |
| Execução de testes | Docker sem rede, 1 GB, 1 CPU, sistema de arquivos só de leitura e timeout |
| Observabilidade | LangSmith: tags por agente, dataset, avaliadores, experimentos e fila de anotação |
| Modelos | Claude (fases 1 e 2) e, sem crédito na API desde a fase 3, **Qwen 2.5 14B local** (Ollama) em todas as medições |
| Interface | Streamlit, com o fluxo transmitido em tempo real e formulários para cada decisão humana |

# 2. Decisões técnicas, bloco a bloco

## 2.1 Bloco 1: do agente ao grafo

**StateGraph.** O Tech Lead virou um grafo com cinco nós: `aparar_historico`, `primeira_chamada`, `raciocinar`,
`portao_aprovacao` e `ferramentas` (`ToolNode` com as 12 ferramentas da etapa 1). O `tools_condition` alterna entre
raciocínio e ação por arestas condicionais, no lugar do laço interno do `AgentExecutor`. A ferramenta que grava passa
por um portão com `interrupt()`: aprovar, editar os argumentos ou rejeitar.

**Persistência.** `SqliteSaver` e uma `thread_id` por conversa. O notebook 06 pausa uma conversa no portão de
aprovação, descarta a instância, abre outra sobre o mesmo arquivo e aprova: a gravação acontece na segunda instância.

**Histórico.** Três técnicas, em lugares diferentes: *filtering* permanente no estado (remove chamadas e observações
dos turnos anteriores aos 2 mais recentes), *trimming* só na chamada ao modelo (orçamento de tokens, sempre começando
numa mensagem humana) e *merging* de mensagens seguidas do mesmo papel. Numa conversa de 6 turnos, o estado caiu de 40
para 20 mensagens e de 6.960 para 2.758 tokens.

**Classificação.** O agente da etapa 1 é um **Router que envolve um laço ReAct**: o ciclo externo é uma Chain fixa
(entender, lembrar, decidir, verificar, aprender), com uma decisão de LLM (a intenção) escolhendo entre dois caminhos;
dentro do "decidir", o modelo escolhe o próximo passo, o que já é agente.

**Plan-and-Execute × ReAct** (Claude, 10 demandas, 22 execuções): os dois acertaram 10/10, mas o Plan-and-Execute
custou 4,4 vezes o tempo e 3 vezes os tokens. O Tech Lead ficou em **ReAct**, porque a maior parte dos pedidos é
consulta curta; o planejamento explícito subiu para o nível do sistema (o supervisor decompõe a demanda entre os
especialistas). A **ordem de chamada fixa** (capacidade e manual sem consultar o modelo) reduziu a latência dos
planejamentos em 14% e os tokens em 9%.

## 2.2 Bloco 2: supervisor, workflow e cooperação

**Supervisor com subgraphs**, nas duas formas do LangGraph: o grafo do Tech Lead como nó (`atender_consulta`, com
chaves compartilhadas) e cada especialista chamado dentro de um nó de delegação, com estado próprio. O mesmo contrato
(`TarefaA2A` → `RespostaAgente`) vale para o subgrafo local e para o A2A.

**Workflow híbrido:** sequencial (Requisitos → Arquiteto → Estimador, cada um depende do artefato anterior), reflexão
(Gerador ↔ qualidade, até 3 iterações, depois escala ao humano) e paralelo (Revisor, QA e Segurança no mesmo
superstep, com `Send`, e o consenso uma vez com os três pareceres).

**Orquestrador.** O LangGraph foi comparado com o AutoGen/Microsoft Agent Framework e o OpenAI Agents SDK em estado e
checkpoint, controle do fluxo, aprovação humana, A2A, observabilidade, dependência de fornecedor e continuidade com a
etapa 1. Ficou o LangGraph: `StateGraph` e subgraphs são os construtos pedidos, o A2A do Agent Server foi verificado
num teste de infraestrutura, o `interrupt()` funciona em qualquer nó (inclusive dentro de um especialista chamado por
A2A) e o agente da etapa 1 entrou sem reescrita. Na fase 7 a escolha foi testada com medição contra o CrewAI
(seção 2.5).

**Protocolo de cooperação.** Memória compartilhada é o quadro (Blackboard): uma seção por artefato, **um dono por
seção**, histórico só de acréscimos com autor e horário; o reducer recusa a escrita fora da seção. O contrato de leitura
(`LEITURAS`) define a fatia que cada agente recebe. Memória privada é a thread de cada especialista; ao supervisor só
volta o artefato.

**A coordenação muda o resultado.** Na execução real com Claude, as revisões corrigiram defeitos reais (uma função
chamada que não existia, erros de JWT que viravam 500), mas o Gerador escreveu testes que **ninguém executou**, e 2
deles falhavam. Reflexão sem execução pode regredir. Isso motivou o QA com execução no sandbox, o maior peso no
consenso e os portões objetivos. A revisão também expôs uma falha **na transição entre agentes**: o parecer do Revisor
ia na DataPart, mas o modelo do Gerador não o achava; os achados passaram a ir também no texto da instrução.

## 2.3 Bloco 3: interoperabilidade, confiabilidade e governança

**A2A.** Cada agente publica o Agent Card nativo do Agent Server, completado com nome, descrição e skills da fábrica.
O supervisor manda `message/send` (ou `message/stream`) com uma `TextPart` (instrução) e uma `DataPart` com a tarefa.
O `contextId` é `uuid5(demanda, agente)` e vira a thread do especialista. Quando falta um dado, o especialista responde
`input-required`, o supervisor pausa e pergunta à pessoa, e a **mesma tarefa** é retomada com `DataPart {"resume": ...}`.
O notebook 08 faz essa troca ao vivo com um Agent Server de demonstração.

**ACP: não se aplica hoje.** Os agentes são do mesmo dono; a troca entre eles é delegação de trabalho, e o custo
(tokens e tempo) é interno, limitado pelo orçamento da demanda. Passaria a se aplicar se a demanda comprasse recursos
pagos (execução de testes em dispositivos, varredura comercial) ou contratasse agentes de terceiros; os pontos de
encaixe (orçamento, autorização humana, custos por agente) já existem.

**Saída estruturada e streaming.** Cada especialista entrega um esquema Pydantic; a demanda termina numa
`EntregaFabrica` (status, histórias, ADR, código, qualidade, auditoria, aprovações, entrega, custo e falhas). Os passos
do supervisor e dos especialistas são transmitidos enquanto acontecem (`updates` + `custom` do LangGraph; SSE do A2A).

**Checkpoints humanos.** **H1** (interrupt e resume): aprovar, editar ou rejeitar o plano antes de qualquer código.
**H2** (authorize): autorizar ou rejeitar a entrega vendo a auditoria de fidelidade. Respostas fora das opções rejeitam;
autorizar contra uma auditoria não fiel exige justificativa (regra criada depois que a execução real da fase 5 autorizou
uma entrega com auditoria não fiel, o risco do "carimbo").

**Double-texting.** As quatro estratégias do Agent Server foram testadas; a fábrica **enfileira** mensagens simultâneas
na mesma conversa e **rejeita** mensagem nova quando há decisão humana pendente ("cancelar" encerra a pendência).
Interromper e reverter foram descartados: deixariam um commit pela metade ou apagariam pareceres já pagos.

**Guardrails e riscos.** Preventivos (allowlist de ferramentas por agente, SQL só de leitura, sandbox sem rede, escrita
só no workspace, limites de rodadas e iterações, orçamento por demanda, efeito externo só depois do H2), monitores
(Auditor, veto da Segurança, watchdog) e fallback humano (escalonamento, orçamento). A análise de riscos ficou ligada a
comportamento observado:

- **Autonomia × controle:** o limite foi posto no **efeito colateral**, não no raciocínio. Tudo o que a fábrica faz
  sozinha é descartável (workspace e commit local); publicar, registrar e gastar além do orçamento exigem uma pessoa.
- **Decepção:** o Qwen respondeu um saldo de sprint sem chamar a ferramenta; o Gerador declarou 7 arquivos alterados
  que não existiam; o Arquiteto afirmou que uma versão vulnerável era segura; e o juiz deu nota 1 contra a própria
  justificativa (seção 3.4). Em todos, a garantia veio de uma **conferência em código**, não do prompt.
- **Responsabilização:** autoria por seção do quadro, rotas com o que foi sugerido e executado, custos por agente,
  `contextId` e `taskId` do A2A, e o responsável de cada decisão humana. A matriz RACI põe a pessoa aprovadora como
  responsável pela especificação, pelo código e pela publicação; o merge fica com o time, fora da fábrica.

## 2.4 Bloco 4: produção, avaliação e monitoramento

**Deployment.** Agent Server do LangGraph com assistants, threads e runs, demonstrado pelo SDK oficial. A imagem de
produção foi gerada com `langgraph build` (os grafos compilam dentro dela, sem `.env`), mas rodá-la exige o plano Plus
do LangSmith; com a conta gratuita, o caminho principal é o `langgraph dev`.

**Supabase com PGVector.** O manual e o código do sandbox migraram para o Postgres, com índice HNSW, funções de busca e
RLS (o papel `anon` só lê). Paridade com o FAISS: mesmo trecho no topo e mesma ordem em 10 de 10 consultas.

**LangSmith.** Tags e metadados por agente nos dois transportes; os traces de uma demanda se acham pelo id dela.

**Dataset e avaliadores multiagente.** 21 casos (duplicatas, quase duplicatas, simples, médias, capacidade, CVE,
ambíguas e uma consulta), com gabarito nas três granularidades. São 12 avaliadores: heurísticos onde há verdade
calculável, `agentevals` na trajetória e LLM-as-judge em aderência e qualidade do ADR, mais uma fila de anotação humana.
Resultados na seção 3.

**Erro real com tracing.** O principal dos 8 erros da fase 6: uma demanda que já existia no backlog era planejada de
novo. O trace mostrou a triagem fazendo três buscas com o termo inteiro do LLM (`'%pagamento pix%'`), todas vazias. A
busca passou a usar radicais das palavras; na avaliação, o caso foi de 676 s e 48 mil tokens para 15 s e 1.254 tokens
(evidência na seção 5).

## 2.5 Bloco 5: síntese pattern-first

**Auditoria.** Os 17 mecanismos de coordenação foram confrontados com a solução descrita em *Agentic Architectural
Patterns*: 6 fiéis, 7 parciais, 1 que não corresponde, 1 ausente e 2 que não se aplicam (Contract-Net, porque cada
capacidade tem um único dono; Swarm, porque o processo exige ordem e trilha de auditoria).

**Parte reconstruída: o roteamento.** O "Agent Router" do meio do fluxo **não correspondia** ao nome: um LLM com dez
regras de ordem escolhia o próximo passo, e as 69 decisões da fase 6 foram todas iguais à ordem padrão, a cerca de
1.420 tokens e 7 a 8 s cada. Foi reconstruído nas duas pontas:

- **Entrada:** Agent Router de fato, com extração de intenção em ação e recurso e um **grafo de capacidades** montado a
  partir dos Agent Cards; par sem dono é recusado. 52 de 52 mensagens no caminho certo, contra 48 do classificador
  antigo, inclusive em 13 frases novas escritas antes da sonda.
- **Meio do fluxo:** controlador do Blackboard, sem LLM: fontes de conhecimento com gatilho, leituras, escritas e
  prioridade; uma elegível espera se lê o que outra vai escrever. A parte do Tech Lead numa demanda caiu de 8,2 mil
  para 2,5 mil tokens.

**Consenso ponderado** no portão de qualidade, onde Revisor, QA e Segurança divergem de fato: portões objetivos não
votáveis (lint, teste falhando, veto) e votação `Σ peso × confiança × voto` com QA 0,40, Revisor 0,35 e Segurança
0,25; aprovar com placar ≥ 0,20, ajustar com ≤ −0,20 e, entre os dois, a pessoa decide.

**Resiliência e auditoria.** Os dois mecanismos: o **Auditor de fidelidade** (fase 5) e o **Watchdog Timeout com retry
adaptativo** (fase 7): prazo pelo p95 móvel de cada agente, até 3 novas tentativas com o prompt alterado conforme a
classe da falha, configuração de contingência na última, circuit breaker por agente e escalada adiada para a pessoa.
Na avaliação, ele recuperou as 2 demandas que teriam caído.

**Diagnóstico da versão 1.** A sobrecarga prevista não era de contexto (o Tech Lead tinha o **menor** prompt do sistema,
1.076 tokens em média, graças ao quadro), e sim de **responsabilidade**: o supervisor fazia triagem, roteamento, laço de
qualidade, consenso, quatro pontos humanos e consolidação, o "agente Deus" do livro. O ponto único de falha foi
confirmado, com três mecanismos de cascata (falha local encerrando a demanda, ferramentas do supervisor sem proteção e o
único slot do modelo local).

**Redesenho hierárquico com `AgentTool`.** O `AgentTool` embrulha um agente como ferramenta LangChain, com nome,
descrição e esquema de entrada tirados do Agent Card. Os coordenadores de célula montam um sub-quadro, escolhem os
membros com o mesmo controlador, repassam perguntas e escalonamentos e devolvem as escritas dos membros (a autoria
continua do especialista). O Tech Lead passou de 10 subordinados e 24 nós para 5 subordinados e 16 nós; o laço de
qualidade e o consenso foram para a célula de Engenharia; uma falha de membro é tratada na célula. A versão 2 rodou por
A2A em três Agent Servers.

**LangGraph × CrewAI.** A célula de qualidade foi implementada também em CrewAI (Flow com `@listen`, `@router(and_(...))`
e `@human_feedback`), nas mesmas condições (mesma tarefa, modelo, prompts, ferramentas e consenso), com tokens contados
pelo log do servidor do Ollama. Os dois acertaram os 4 vereditos; o CrewAI gastou cerca de **metade** (123 a 147 s e
19 a 20 mil tokens, contra 240 a 291 s e 34 a 49 mil). A comparação revelou um defeito: o QA em LangGraph executou a
mesma suíte 18 vezes seguidas, e a proteção contra chamada repetida que o CrewAI traz pronta foi escrita no grafo base
dos especialistas. A fábrica **continua em LangGraph** pelos pontos humanos (pausa com checkpoint que atravessa três
servidores, contra um LLM que interpreta o texto da pessoa no `@human_feedback`), pela autoria no quadro (no Flow do
CrewAI qualquer método escreve em qualquer parte do estado) e pela rastreabilidade (o defeito das 18 execuções só
apareceu no LangSmith).

# 3. Resultados da avaliação

## 3.1 Configuração

Mesmo dataset de 21 casos, escopo **planejamento** (da demanda até o H1), Qwen 2.5 14B local como sistema e como juiz,
ferramentas pelo MCP e RAG no Supabase. A metade de código foi medida numa execução real (fase 5) e na comparação de
frameworks (fase 7), porque cada demanda completa leva perto de uma hora com o modelo local. Os experimentos estão no
LangSmith (registro em `docs/registro-langsmith.md`); as notas dos avaliadores heurísticos e do juiz corrigido foram
reaplicadas às saídas gravadas, do mesmo jeito para todos os sistemas.

## 3.2 Três granularidades

<!-- TABELA_GRANULARIDADES -->

O que cada granularidade mostrou na fase 6, e o que isso mudou:

- **Resposta:** o resultado final quase sempre era aceito.
- **Passo:** o problema estava no meio: capacidade 0,79 (o Estimador deixava campos vazios e a conferência marcava
  "conferido") e CVE 1/2.
- **Trajetória:** explicava o porquê: 3 das 20 demandas foram para o caminho de consulta, sem passar pelos
  especialistas. É a falha **na transição entre agentes** que o enunciado prevê. Virou o primeiro ponto da fase 7, e a
  trajetória foi de 0,81 para 0,95.

## 3.3 Agente único × multiagente

<!-- TABELA_COMPARACAO -->

1. **A conclusão da fase 6 foi revista.** Com o juiz antigo, a aderência dava 0,95 contra 0,91, e a leitura foi "no
   planejamento, o multiagente não paga o que custa". Com o juiz corrigido, é 0,87 contra 0,67: o multiagente entrega
   planos mais completos, ao custo de 2,8 vezes os tokens e 3,5 vezes o tempo. Só 3 dos 24 pontos que faltaram ao
   agente único falam de ADR; o resto são pontos da própria demanda (testes por regra, estorno parcial, escopo).
2. **Depois do redesenho**, o multiagente passou o agente único também em duplicidade, planos e capacidade, empatou em
   CVE e esclarecimento, e o custo continuou da mesma ordem. A ressalva é o juiz: ele ainda é o mesmo modelo do sistema,
   e a calibração contra as notas humanas está pendente.
3. **O que as métricas de planejamento não medem:** o ADR, a trajetória auditável por especialista e a metade de
   código (revisão, QA no sandbox e segurança), que o agente único nem faz.
4. **Mais agentes, mais superfície de falha:** dos 8 erros reais da fase 6, 5 estavam em peças que só o multiagente tem.

## 3.4 Erros reais e achados

| Fase | Achado | Correção |
|---|---|---|
| 6 | triagem não achava a duplicata (erro principal) | busca por radical, no projeto |
| 6 | subprocesso MCP com o cwd do Agent Server | cwd e `PYTHONPATH` da raiz |
| 6 | traces do A2A sem tag | tags embutidas no grafo publicado |
| 6 | resposta em texto derrubava o portão de registro | aceita texto; na dúvida, rejeita |
| 6 | geração descontrolada de 17 mil tokens por 23 min | limite de saída e timeout do cliente |
| 6 | `print` no stdout do MCP corrompia o JSON-RPC | stdout só para o protocolo |
| 6 | agente único perguntava o projeto em 15 de 21 casos | projeto citado detectado sem LLM |
| 6 | Estimador com campos vazios marcados como conferidos | campo vazio recebe o valor da ferramenta |
| 7 | nenhum agente do planejamento tinha ferramenta de vulnerabilidade (o acerto da fase 6 era sorte de um roteamento errado) | conferência de dependências no Arquiteto |
| 7 | o ADR afirmava segura uma versão com CVSS 9,3 | a conferência examina também o texto do ADR |
| 7 | o QA executou a mesma suíte 18 vezes | proteção contra chamada repetida |
| 7 | `tem_repositorio` congelado quando o projeto chegava na resposta | recalculado a cada passo |
| 8 | **o juiz escrevia a nota como 1, 10 ou 100 contra a própria justificativa** | nota calculada das listas do juiz |

**O juiz.** Ao documentá-lo, a análise das notas gravadas mostrou que nenhuma era intermediária e que havia casos com
nota 1,0 e `aderente=False`. A saída bruta do Qwen confirmou: ele escrevia `"nota": 1` com 2 pontos atendidos e 1
faltante, e às vezes `"nota": 10.0` ou `100.0`; o código limitava a nota a [0, 1], e tudo virava 1,0. A nota passou a ser calculada
pelas listas que o próprio juiz produz, e as saídas gravadas foram rejulgadas:

<!-- TABELA_REJULGAMENTO -->

Em 69 dos 113 julgamentos, o modelo escreveu a nota na escala de 0 a 10 ou de 0 a 100. O ADR deixou de dar 1,00 em
todos os casos, e a comparação da seção 3.3, que já usa as notas corrigidas, mudou de conclusão. É o mesmo padrão dos
outros achados: o modelo afirma um número que a própria evidência dele desmente, e a garantia vem de uma conta em código.

## 3.5 LangGraph × CrewAI

| Variante | | LangGraph, 1ª rodada | LangGraph, com a proteção | CrewAI |
|---|---|---|---|---|
| limpa (esperado: aprovar) | veredito | aprovar (0,95) | aprovar (0,95) | aprovar (1,00) |
| | tempo · chamadas · tokens | 285 s · 10 · 36.304 | 240 s · 11 · 34.062 | 123 s · 6 · 18.754 |
| com defeito (esperado: ajustar) | veredito | ajustar (−0,01) | ajustar (−0,51) | ajustar (−0,35) |
| | tempo · chamadas · tokens | 1.339 s · 30 · 219.417 | 291 s · 13 · 48.915 | 147 s · 6 · 19.963 |

Linhas de código (sem comentários): LangGraph, líder 72 e coordenador genérico 181 (serve às duas células), mais o
`AgentTool` 33; CrewAI, célula 141, esquemas duplicados 37 e ponte 50.

# 4. Limitações e melhorias

- **Um modelo local para tudo.** Sem crédito na API, o Qwen 2.5 14B é o sistema, o agente único e o juiz. Com ele, o
  Gerador não entrega código de forma confiável (fase 5), e a metade de código foi medida numa execução só. Melhoria:
  repetir a avaliação com Claude, completa e com o Gerador num modelo maior (`ANTHROPIC_MODEL_AGENTE`).
- **Juiz igual ao sistema, e calibração humana pendente.** A fila de anotação existe, e a calibração está pronta
  (`scripts/calibrar_juiz.py`), mas as notas humanas ainda não foram dadas.
- **Amostra pequena.** 21 casos por sistema e uma rodada (mais as reexecuções), com variância visível entre rodadas.
- **Identidade de quem aprova.** Na interface, o responsável é texto livre; em produção, deve vir do SSO.
- **Agent Server em Docker sem licença.** A imagem foi gerada e verificada, mas não executada como servidor.
- **Cancelamento remoto.** A tentativa abandonada pelo watchdog termina pelo limite de saída; `tasks/cancel` no A2A é a
  melhoria.
- **Contract-Net** passaria a se aplicar com vários agentes por skill (por exemplo, um Gerador em Claude e outro no Qwen,
  escolhidos por custo).
- **Segurança como veto, fora da votação:** a calibração mostrou que o "aprova" da Segurança significa "não achei
  vulnerabilidade"; a mudança pede novos dados do escopo completo.

# 5. Evidência de execução

## 5.1 Tracing do erro real (LangSmith)

![Figura 3. Árvore dos traces do erro real 1, exportada da API do LangSmith: antes, três buscas vazias e 1.842 s de planejamento; depois, uma busca que acha a história 133 e encerra a demanda como duplicata.](figuras/traces_erro1.svg)

## 5.2 Experimentos no LangSmith

<!-- TABELA_EXPERIMENTOS -->

## 5.3 Watchdog na avaliação real

| Demanda | Agente | Tentativas | Recuperação |
|---|---|---|---|
| simples-listar-pagador | Estimador | 1ª e 2ª: prazo de 426 s esgotado | 3ª, com a mutação "só as chamadas indispensáveis": concluída em 168 s |
| media-tentativas | Arquiteto | 1ª: `prediction aborted, token repeat limit reached` | 2ª, com a mutação de concisão: concluída em 112 s |

## 5.4 Execução nos notebooks e na interface

<!-- CAPTURAS -->

Os notebooks 06 a 10 foram executados de cima a baixo em modo demonstração, com as saídas gravadas: o grafo do Tech
Lead e a retomada em outra instância (06); a demanda transmitida em streaming, o superstep paralelo e a escrita recusada
no quadro (07); a troca A2A ao vivo com o Agent Server, os três caminhos do H1 e do H2, a recusa por double-texting e
cada guardrail acionado (08); assistants, threads e runs pelo SDK, os 12 avaliadores e o antes e depois do erro 1 (09);
o Agent Router, o controlador, o consenso, o watchdog e as versões 1 e 2 lado a lado (10).

# 6. Uso de inteligência artificial

Conforme a política "Sinal Verde" da disciplina, declaro o uso do **Claude Code** (Anthropic, com modelos Claude) como
assistente de engenharia em todo o projeto: no planejamento das fases a partir do enunciado e do plano de evolução, na
escrita do código, dos testes, dos notebooks e dos documentos, na execução das avaliações e das comparações, na análise
dos traces e na redação deste relatório. As decisões de projeto (topologia, escopo, modelo local, o que manter em
LangGraph) foram tomadas por mim a partir das propostas e das evidências apresentadas pela ferramenta.

A verificação não dependeu da ferramenta: 181 testes automatizados; números tirados de execuções reais gravadas
(`relatorio/etapa2/`, LangSmith, log do servidor do Ollama); e conferência das afirmações contra os dados, que foi
justamente o que expôs vários dos achados deste relatório (a CVE "segura", o laço de 18 execuções, a nota do juiz).
O sistema desenvolvido usa, por sua vez, modelos Claude (API da Anthropic, fases 1 e 2), o Qwen 2.5 14B (Ollama) e
modelos abertos da Hugging Face (embeddings e NLI).

# Referências

- Enunciado do projeto e plano de evolução da disciplina (`docs/`).
- *Agentic Architectural Patterns* (tradução usada na disciplina): cap. 5 a 11.
- LangChain. *A2A endpoint in Agent Server*; *Double-texting*; *Migrate from langgraph-supervisor*. docs.langchain.com,
  consultados em 26/11/2026.
- Documentação do LangGraph 1.2, do LangSmith e do CrewAI 1.15.
- Agentic Commerce Protocol (OpenAI e Stripe), versão de abril de 2026.
- Repositório do AutoGen e anúncio do Microsoft Agent Framework 1.0 (abril de 2026); documentação do OpenAI Agents SDK.

# Apêndice: mapa rubrica → evidência

| Bloco | Item | Evidência |
|---|---|---|
| 1 | StateGraph; checkpointer; histórico; LLM Call/Chain/Router; ReAct com ToolNode; Plan-and-Execute | notebook 06; `agentes/tech_lead/grafo.py`, `historico.py`, `plan_execute.py` |
| 2 | Supervisor com subgraphs; workflow híbrido; comparação de orquestradores; cooperação; verificação cruzada | notebook 07; `supervisor.py`, `grafo/estado.py` |
| 3 | A2A; ACP; saída estruturada e streaming; checkpoint humano; double-texting; guardrails e riscos | notebook 08; `a2a/transporte.py`, `fabrica.py`, `grafo/guardrails.py`; vídeo |
| 4 | Deployment; LangSmith; Supabase com PGVector; dataset e avaliadores; três granularidades; erro real | notebook 09; `evals/`, `supabase/`, `docs/registro-langsmith.md` |
| 5 | Padrão por mecanismo; reconstrução; consenso; watchdog e auditor; hierarquia com AgentTool; CrewAI | notebook 10; `agent_router.py`, `grafo/controle.py`, `a2a/watchdog.py`, `agentes/base/agent_tool.py`, `comparacao/` |
