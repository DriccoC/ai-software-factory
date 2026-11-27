# Fase 7: Redesenho pattern-first — resultados

Fase 7 do [planejamento](plano-implementacao.md), bloco 5 do enunciado. Critério de aceite: auditoria escrita, uma parte reconstruída, versão hierárquica funcionando e comparação de frameworks justificada.

**Referência dos padrões:** *Agentic Architectural Patterns*, na tradução usada na disciplina:

- cap. 5, Coordenação Multiagente;
- cap. 6, Explicabilidade e Conformidade;
- cap. 7, Robustez e Tolerância a Falhas;
- cap. 8, Interação Humano-Agente;
- cap. 9, Padrões de Agente;
- cap. 10, Padrões de Sistema;
- cap. 11, Agentes que Aprendem.

Os números citados vêm da avaliação da [fase 6](fase6-avaliacao-producao.md).

## F7.1 Auditoria: o padrão de cada mecanismo

Para cada mecanismo de coordenação, a tabela dá o padrão que ele diz implementar, onde está no código e se corresponde de fato à solução descrita no livro:

- **fiel:** faz o que a solução do padrão descreve;
- **parcial:** tem a estrutura do padrão, mas falta uma parte essencial;
- **não corresponde:** o nome não descreve o que o mecanismo faz.

| # | Mecanismo | Onde | Padrão | Correspondência |
|---|---|---|---|---|
| 1 | Decidir se a mensagem é demanda ou consulta | `no_classificar` (supervisor) | Agent Router, cap. 5 | **parcial** |
| 2 | Escolher o próximo passo da demanda | `no_roteador` (supervisor), chamado de "Agent Router" no código | Agent Router, cap. 5; controlador do Blackboard, cap. 5 | **não corresponde** |
| 3 | Delegar e compor o resultado | `delegar_<agente>`, `consolidar`, transporte A2A | Supervisor, cap. 5; Agente Delega para Agente, cap. 8 | **fiel**, com uma lacuna no tratamento de falhas |
| 4 | Estado compartilhado | `QuadroFabrica`, `escrever_no_quadro`, `PERMISSOES`, `LEITURAS` (`grafo/estado.py`) | Blackboard Knowledge Hub, cap. 5 | **parcial**: o quadro é fiel, o controlador não |
| 5 | Portão de qualidade | `despachar_qualidade` (Send) e `consenso` (`grafo/consenso.py`) | Consenso de Execução Paralela, cap. 7 | **parcial** |
| 6 | Laço Gerador ↔ qualidade | rodadas `aplicar_ajustes`, limite de iterações | Raciocínio Estruturado e Autocorreção, cap. 9, entre agentes | **fiel** |
| 7 | Pergunta de especialista, escalonamento, H1 e H2 | `perguntar_usuario`, `escalar_humano`, `aprovar_plano`, `autorizar_entrega` | Agente Chama Humano, cap. 8 | **fiel** |
| 8 | Escalar só depois da recuperação automática | `escalar_humano` depois do limite de iterações | Estratégia de Escalada Adiada, cap. 7 | **parcial** |
| 9 | Auditoria de fidelidade | `avaliador_auditor` (`auditar_fidelidade`) | Auditoria de Fidelidade de Instruções, cap. 6 | **fiel** |
| 10 | Catálogo de agentes | Agent Cards, `scripts/registrar_agentes.py`, `/.well-known/agent-card.json` | Registro de Ferramentas e Agentes, cap. 10 | **parcial** |
| 11 | Permissões por agente | allowlist de ferramentas (`grafo/guardrails.py`), dono de cada seção do quadro | Autenticação e Autorização de Agentes, cap. 10 | **parcial**: só autorização |
| 12 | Orçamento por demanda | `grafo/orcamento.py`, interrupt "ampliar ou encerrar" | Gerenciamento de Custos e Tokenomics, cap. 11 | **fiel** |
| 13 | Persistência a cada passo | checkpointer do LangGraph, Agent Server | Checkpointing Incremental, cap. 7 | **fiel** |
| 14 | Timeout e recuperação de agente travado | timeout fixo de 600 s (A2A) e 180 s (MCP), sem fallback | Watchdog Timeout Supervisor, cap. 7 | **ausente** |
| 15 | Alocação de tarefas | o Estimador sugere quem do time assume cada história | Mercado de Contratos (Contract-Net), cap. 5 | **não se aplica** |
| 16 | Coordenação descentralizada | — | Arquitetura de Enxame, cap. 5 | **não se aplica** |
| 17 | Contenção de falhas por subárvore | um só nível de supervisão | Árvore de Supervisão com Capacidades Protegidas, cap. 5 | **parcial**; é o alvo da F7.5 |

### Os mecanismos que não correspondem ou correspondem em parte

**1. Classificação da entrada (Agent Router parcial).** O padrão do livro tem duas etapas. Primeiro, um LLM extrai a intenção num esquema rígido de **ação** (verbo) e **recurso** (substantivo). Depois, um **grafo de capacidades** diz qual agente atende aquele par; se não houver caminho no grafo, a solicitação é recusada.

O nosso classificador escolhe direto uma de cinco intenções que misturam verbo e assunto: `planejar_demanda`, `consultar_backlog`, `checar_dependencia`, `consultar_padrao` e `conversa_geral`. Uma demanda que cita uma biblioteca, como "quero validar os tokens com a pyjwt 2.8.0", disputa entre "planejar" (o verbo) e "dependência" (o assunto). Na fase 6, 3 de 20 demandas foram parar no caminho de consulta (nova-relatorio-semanal, cve-pyjwt, dup-mfa-app), e isso derrubou trajetória, capacidade e CVE nesses casos. Não há grafo de capacidades: o destino está escrito no código (`INTENCOES_DE_DEMANDA`).

**2. O "Agent Router" do meio do fluxo (não corresponde).** O nó `roteador` não roteia uma solicitação para quem tem a capacidade: ele controla a ordem de um processo. Um LLM recebe dez regras de ordem ("Requisitos, Arquiteto e Estimador atuam uma vez...", "com o plano estimado, a pessoa aprova...") e escolhe o próximo passo. O guardrail `executavel` troca a escolha pela ordem padrão quando ela não pode acontecer. Nas 69 decisões da fase 6:

| Medida | Valor |
|---|---|
| Decisões iguais à ordem padrão | 69 de 69 |
| Correções do guardrail | 0 |
| Custo por decisão | cerca de 1.420 tokens e 7 a 8 s |
| Custo por demanda planejada | cerca de 4 decisões: 5,7 mil tokens e 30 s |

Na prática, é uma sequência fixa que paga uma chamada de LLM a cada passo e acrescenta um ponto de falha. Também não é o controlador do Blackboard: lá, o controlador seleciona as fontes de conhecimento elegíveis pelo estado do quadro, enquanto aqui a elegibilidade existe (`executavel`), mas a escolha é delegada a um LLM que só repete a ordem.

**4. Blackboard (o quadro é fiel, o controlador não).** O quadro cumpre o que o padrão pede:

- repositório central de contribuições tipadas (seções com dono);
- histórico só de acréscimos (`historico`, com autor e hora);
- fontes de conhecimento que não se falam diretamente, porque os especialistas só leem a fatia que o contrato permite e só escrevem na própria seção.

O que falta é o controlador, que no padrão arbitra o ciclo postar → avaliar → integrar e escolhe quem contribui a partir do estado do quadro. Aqui, a escolha é a do item 2, e a avaliação das contribuições só existe em pontos isolados: a conferência dos números do Estimador e o Auditor no fim.

**5. Consenso (parcial).** No livro, o Consenso de Execução Paralela invoca vários agentes independentes para a **mesma tarefa** e aceita o resultado quando as saídas concordam. Se divergem, escala. O nosso portão tem o paralelismo, a comparação e o escalonamento na divergência ("indeciso"). Mas Revisor, QA e Segurança não fazem a mesma tarefa, porque cada um julga um aspecto diferente. O resultado é uma votação ponderada entre pareceres heterogêneos, não uma verificação por redundância.

O sintoma apareceu na calibração (F6.7): o "aprova" da Segurança significa "não achei vulnerabilidade", e ela aprovou 3 rodadas em que não havia código. Os portões objetivos (lint, suíte falhando, veto) é que fazem o papel de verificação dura.

**8. Escalada adiada (parcial).** No portão de qualidade, a escalada é adiada como o padrão manda: o Gerador tenta até o limite de iterações e só então a decisão sobe para a pessoa. Na falha de um especialista, não: não há nova tentativa, agente de contingência nem escalonamento, e a demanda simplesmente termina como "falhou". Foi o que aconteceu no achado 9 da fase 6 e nos 3 timeouts do erro 6. O livro também diz que, na Arquitetura Supervisor, o supervisor deve ser "o manipulador central de falhas", com nova tentativa, agente de backup ou falha graciosa. Essa é a lacuna do item 3.

**10 e 11. Registro e autorização (parciais).**

- **Registro:** os agentes se registram no Agent Server com o Agent Card, que é o "livreto amarelo" do padrão, mas o supervisor não descobre ninguém por ele: a lista de especialistas é fixa no código (`ESPECIALISTAS`).
- **Autorização:** existe por papel (allowlist de ferramentas, dono de cada seção). Não há autenticação com identidade verificável por agente, o que é aceitável num ambiente local, mas fica registrado como limite.

**14. Watchdog (ausente).** Existem timeouts fixos, 600 s no transporte A2A e 180 s nas ferramentas MCP, mas sem o resto do padrão: cancelamento com fallback, agente ou modelo de contingência e circuit breaker. O timeout fixo nem corresponde ao tempo medido de cada agente (ver F6.7).

### Os que não se aplicam

- **Mercado de Contratos (Contract-Net).** O padrão leiloa uma tarefa entre agentes com capacidades sobrepostas e custo, carga ou confiança variáveis. Na fábrica, cada capacidade tem um único dono, e nenhum par de agentes disputa a mesma skill. A "alocação" que existe é a sugestão do Estimador de quem do **time humano** assume cada história, feita com dados do backlog e sem lances. O padrão passaria a se aplicar se houvesse vários agentes para a mesma skill com custos diferentes, por exemplo um Gerador com o Claude e outro com o Qwen, escolhidos por orçamento e disponibilidade. Fica registrado como extensão possível, sem reconstrução nesta fase.
- **Arquitetura de Enxame.** O processo de software desta fábrica tem ordem e responsabilidade definidas: especificação antes de código, aprovação humana antes de publicar, auditoria antes da entrega. Passagens ponto a ponto sem coordenador perderiam a trilha de auditoria e os portões H1 e H2, que são justamente os requisitos de controle da fase 5. O livro recomenda o enxame para ambientes imprevisíveis em que a falha de um componente não pode parar o sistema; aqui, a previsibilidade é requisito.

### O que a auditoria manda reconstruir

| Lacuna | Fase |
|---|---|
| O roteamento: a classificação da entrada (item 1) e o controle do próximo passo (itens 2 e 4) | F7.2 |
| O tratamento de falhas do supervisor: Watchdog e escalada adiada na falha de agente (itens 3, 8 e 14) | F7.3 |
| A contenção de falhas por subárvore (item 17) | F7.5, versão hierárquica |
| A Segurança como veto, fora da votação (item 5) | registrada como proposta; muda o critério do portão e pede nova calibração com dados do escopo completo |

## F7.2 Parte reconstruída: o roteamento

A auditoria apontou o roteamento como a parte que não corresponde aos padrões nomeados. Ele foi reconstruído nas duas pontas: a entrada da mensagem e a escolha do próximo passo da demanda.

### Entrada: Agent Router com grafo de capacidades

`fabrica_agentica/agentes/tech_lead/agent_router.py` implementa as duas etapas do padrão:

1. **Extração de intenção** com esquema rígido (`IntencaoRoteavel`):
   - a **ação**: `implementar`, `corrigir`, `consultar`, `verificar` ou `conversar`;
   - o **recurso**: `funcionalidade`, `backlog`, `sprint`, `norma`, `dependencia` ou `conversa`;
   - as entidades: projeto, sprint, pacote, versão e pessoa.

   A descrição da ação diz que pedir uma funcionalidade que usa uma biblioteca é `implementar`, não `verificar`. O assunto citado não decide o destino.
2. **Roteamento restrito pelo grafo:** cada skill do Agent Card declara as capacidades que atende (`Skill.atende`, pares `ação:recurso`). O grafo é montado a partir dos cartões, e o par extraído é procurado nele:
   - `atender_demanda` reivindica `implementar` e `corrigir` uma `funcionalidade`;
   - `atender_consulta` reivindica `consultar` e `verificar` os recursos de informação, mais `conversar`;
   - um par sem dono é recusado sem executar nada (nó `fora_do_escopo`).

   A decisão fica no estado (`entrada`) e no quadro da demanda.

**Antes e depois** (`scripts/sondar_roteamento.py`, Qwen 2.5 14B, `relatorio/etapa2/fase7_roteamento_entrada.json`). O que se mede é se a mensagem vai pelo caminho certo, demanda ou consulta:

| Conjunto | Mensagens | Classificador antigo | Agent Router novo |
|---|---|---|---|
| Dataset da fase 6 | 21 | 18 | **21** |
| Consultas do conjunto de avaliação da etapa 1 | 18 | 18 | **18** |
| Frases novas, escritas antes de rodar a sonda | 13 | 12 | **13** |
| **Total** | 52 | 48 (92%) | **52 (100%)** |

- **Os 3 erros do antigo no dataset** são os desvios da fase 6: dup-mfa-app, nova-relatorio-semanal e cve-pyjwt.
- **O erro do antigo nas frases novas** é do mesmo tipo: "quero trocar a requests pela httpx no cliente de faturas" virou consulta de dependência. Como essa frase não estava em nenhum prompt nem dataset, o acerto do novo é evidência de que a correção generaliza, e não de que decorou os casos que a motivaram.
- **Latência:** praticamente igual, 3,1 s por mensagem contra 3,8 s.

A primeira versão do grafo recusou uma consulta da etapa 1: "Existe alguma issue no GitHub sobre login social?" foi extraída como `verificar:sprint`, um par sem dono. A correção foi no grafo, não no prompt. "Verificar" qualquer recurso de informação é consulta, então a skill de consulta passou a reivindicar `verificar` para todos eles. O arquivo da sonda guarda as duas versões. As intenções extraídas pelo Qwen são as da execução, e só o grafo foi reaplicado.

### Meio do fluxo: controlador do Blackboard

`fabrica_agentica/grafo/controle.py` substitui o LLM que escolhia o próximo passo. Cada **fonte de conhecimento** é declarada no supervisor (`FONTES`) com:

- **gatilho:** quando pode contribuir, uma condição sobre o quadro (`executavel`);
- **lê:** as seções de que depende (o contrato `LEITURAS`);
- **escreve:** a seção em que contribui;
- **prioridade:** a ordem do processo, usada só para desempatar.

Os passos humanos H1 e H2 também são fontes, porque escrevem em `aprovacoes`. Cada ciclo do controlador tem três etapas:

1. **Seleção:** as fontes com o gatilho ativo.
2. **Dependência:** uma elegível espera se lê uma seção que outra elegível vai escrever. Com a especificação pronta, Arquiteto e Estimador são elegíveis, mas o Estimador lê a `arquitetura`, então espera o Arquiteto. A ordem sai dos dados, não de uma lista.
3. **Resolução de conflito:** entre as que sobram, vence a de maior prioridade. Num ciclo de dependência, que não ocorre no fluxo atual, também vale a prioridade.

O registro de cada rota guarda as elegíveis, as que esperaram e o motivo. Exemplo real do teste: `arquiteto: gatilho ativo; também elegíveis: estimador; estimador espera arquitetura`.

**O que muda:**

| | Versão 1 (LLM com dez regras de ordem) | Versão 2 (controlador do quadro) |
|---|---|---|
| Decisões iguais à ordem padrão | 69 de 69 | as mesmas, por construção |
| Chamadas de LLM por passo | 1, de cerca de 1.420 tokens e 7 a 8 s | 0 |
| Custo por demanda planejada | cerca de 5,7 mil tokens e 30 s | 0 |
| Custo por demanda completa (cerca de 12 passos) | cerca de 17 mil tokens e 1,5 min | 0 |
| Explicação da escolha | justificativa em texto livre do LLM | elegíveis, dependências e prioridade |
| Pontos de falha | o LLM do roteador e o guardrail que o corrige | nenhum LLM |

Os testes que exercitavam a correção da escolha do LLM pelo guardrail perderam o sentido e viraram testes do controlador (`tests/test_fase7_redesenho.py`, `tests/test_fase2_fabrica.py`, `tests/test_fase3_revisao.py`). O efeito de ponta a ponta está na avaliação da versão da fase 7 (ver F7.4).

**Regressão evitada.** Na primeira versão, uma demanda nova sem projeto herdava o projeto da demanda anterior da mesma conversa, porque as entidades da sessão eram mescladas. O teste da interface pegou o erro. O projeto de uma demanda nova passou a vir só da própria mensagem, e, se faltar, o Requisitos pergunta.

## F7.3 Watchdog Timeout com retry adaptativo

`fabrica_agentica/a2a/watchdog.py` embrulha o transporte (local ou A2A) com a mesma interface. Assim, toda chamada a especialista passa por ele, inclusive os três ramos paralelos do portão de qualidade. `FABRICA_WATCHDOG=0` desliga o watchdog, para comparação.

| Elemento do plano | Como ficou | Padrão (cap. 7) |
|---|---|---|
| Timeout = max(base, 1,5 × p95 móvel) | `max(60 s, 1,5 × p95)` das últimas 50 durações do agente. Até a 5ª medida vale o prazo calibrado na F6.7, por exemplo Estimador 426 s e Requisitos 482 s | Watchdog Timeout Supervisor |
| Até 3 novas tentativas com backoff exponencial | 2 s, 4 s, 8 s (`FABRICA_WATCHDOG_TENTATIVAS`, `FABRICA_WATCHDOG_BACKOFF_S`). A falha é classificada e a instrução da próxima tentativa muda conforme a classe (tabela abaixo) | Nova Tentativa Adaptativa com Mutação de Prompt |
| Modelo de contingência | a última tentativa usa `criar_llm(contingencia=True)`. Com o Ollama, `OLLAMA_MODEL_CONTINGENCIA` se houver outro modelo; senão, o mesmo modelo com penalidade de repetição 1,3 e temperatura 0,4. Com a Anthropic, `ANTHROPIC_MODEL_CONTINGENCIA` | Watchdog (fallback) |
| Circuit breaker por agente | 3 chamadas seguidas que falharam mesmo com as novas tentativas abrem o circuito por 5 minutos. Nesse tempo, a chamada falha na hora, sem gastar tempo nem tokens. Depois, uma chamada de teste fecha o circuito ou o abre de novo | Árvore de Supervisão (lógica de recuo) |
| Depois de tudo | o supervisor escala para a pessoa com o pacote de contexto (agente, erro, tentativas): tentar de novo ou encerrar. Antes, a demanda simplesmente acabava como "falhou" | Estratégia de Escalada Adiada; Agente Chama Humano |

| Classe da falha | Exemplo real | O que a nova tentativa faz |
|---|---|---|
| repetição | `prediction aborted, token repeat limit reached` (achado 9 da fase 6) | pede concisão e nenhuma chamada de ferramenta repetida |
| formato | artefato fora do esquema, JSON inválido | pede o esquema exato, com todos os campos |
| tempo | prazo do watchdog esgotado | pede só as chamadas indispensáveis |
| transitória | conexão recusada, 5xx | repete sem mudar a instrução |
| permanente | assistant inexistente, escrita não permitida | não repete |

Cada nova tentativa roda numa **thread nova do especialista** (`contexto_a2a(demanda, agente, tentativa)`), e o mesmo vale para as rodadas pedidas pela pessoa. O que a tentativa abandonada ainda escrever não se mistura à nova.

O histórico das tentativas vai para os custos da demanda (`tentativas` e `watchdog`) e para o stream da interface, como o evento `watchdog` com "tentativa 2/4 depois de falha de repetição (mutação do prompt)". É o que o vídeo mostra (F8.4).

**Testes** (`tests/test_fase7_redesenho.py`, com transporte e relógio falsos):

- nova tentativa com a mutação certa e numa thread nova;
- contingência só na última tentativa;
- backoff de 2, 4 e 8 s;
- corte pelo prazo;
- falha permanente sem nova tentativa;
- prazo pelo p95 móvel;
- circuito abrindo, falhando na hora e fechando depois da pausa;
- ponta a ponta: o Arquiteto falha nas 4 tentativas, a demanda pausa com o pacote de contexto, a pessoa pede nova rodada, e as tentativas continuam em threads novas até o plano.

**Limite conhecido.** No transporte local, a tentativa abandonada não pode ser interrompida à força: ela termina sozinha no limite de saída e no timeout do cliente do modelo (erro 5 da fase 6). No A2A, o pedido HTTP é encerrado, mas a run no Agent Server termina pelo mesmo limite. Cancelar a run remota (`tasks/cancel`) fica como melhoria.

## F7.4 Diagnóstico das limitações da versão 1

O plano previa duas limitações da versão 1, em que o Tech Lead coordena os 10 especialistas diretamente: **sobrecarga**, com todo resultado entrando no contexto dele, e **ponto único de falha**. Os dados da fase 6 confirmam a segunda e corrigem a primeira.

### Sobrecarga: não é de contexto, é de responsabilidade

Tamanho do prompt das chamadas ao modelo, por agente, nas duas rodadas da avaliação (Qwen 2.5 14B, traces do LangSmith):

| Agente | Chamadas | Prompt médio | p95 | Máximo |
|---|---|---|---|---|
| Arquiteto | 115 | 3.922 | 6.554 | 8.842 |
| Estimador | 146 | 3.487 | 4.856 | 6.418 |
| Requisitos | 72 | 2.051 | 4.172 | 4.595 |
| **Tech Lead** | 153 | **1.076** | **2.779** | 5.989 |

O Tech Lead tem o **menor** contexto do sistema, e o prompt do roteador ficou estável em cerca de 1.350 tokens do começo ao fim de cada demanda. O máximo, 5.989, é do caminho de consulta, o ReAct da fase 1. O motivo é o Blackboard: os resultados dos especialistas vão para o quadro, e o supervisor só lê a situação resumida (`situacao`) e as fatias que repassa. A hipótese de "todo resultado entra no contexto dele" não se confirma.

A sobrecarga real é de **responsabilidade**. O supervisor da versão 1 (`supervisor.py`, 849 linhas) faz:

- classificação da entrada e triagem;
- roteamento e delegação a 10 especialistas;
- o laço Gerador ↔ qualidade, com fan-out, consenso, limite de iterações e escalonamento;
- quatro pontos humanos (H1, H2, escalonamento e orçamento);
- consolidação e memória de longo prazo.

O livro, nas diretrizes da Arquitetura Supervisor, alerta exatamente contra isso: o "agente Deus", em que o orquestrador acumula lógica de domínio. O laço de qualidade é trabalho de engenharia, não de coordenação, e está dentro do Tech Lead.

### Ponto único de falha: confirmado, e com cascata

Das 27 execuções de demanda da fase 6 (21 mais 6 refeitas), 4 caíram:

| Demanda | Onde falhou | O que se perdeu |
|---|---|---|
| simples-vencimento (1ª) | timeout de uma consulta SQL **na triagem do Tech Lead** | a demanda inteira, sem nada produzido |
| ambigua-sem-projeto | idem | idem |
| media-tentativas | timeout de uma ferramenta do Estimador | o trabalho pronto de Requisitos e Arquiteto: 608 s e cerca de 30 mil tokens |
| simples-vencimento (2ª) | repetição abortada no Arquiteto (achado 9) | o trabalho pronto do Requisitos: 272 s e 11,7 mil tokens |

Três mecanismos de cascata aparecem nesses dados:

1. **Uma falha local encerra a demanda inteira** e descarta o trabalho dos agentes que já tinham concluído. Não havia nova tentativa nem escalonamento na falha de agente.
2. **As ferramentas do próprio Tech Lead não tinham proteção nenhuma.** Duas das quatro quedas foram na triagem, antes de qualquer especialista. Como o supervisor é o único caminho, uma falha nele é falha de tudo.
3. **Recurso compartilhado.** A geração descontrolada do erro 5, numa chamada do Estimador, segurou por 23 min o único slot do Ollama, e outra demanda esperou 818 s na fila. É uma cascata entre demandas, invisível na arquitetura lógica.

### O que cada fase ataca

| Limitação | Resposta | Onde |
|---|---|---|
| Falha de especialista encerra a demanda | watchdog com novas tentativas, contingência, circuit breaker e escalada adiada | F7.3 |
| Ferramentas do Tech Lead sem proteção | nova tentativa em timeout ou conexão nas ferramentas da triagem (`with_retry`) | F7.4, `no_triagem` |
| Geração descontrolada ocupando o modelo | limite de saída e timeout do cliente | F6.8, erro 5 |
| Supervisor "Deus" com o laço de qualidade dentro | célula de Engenharia com o próprio coordenador, que resolve o laço Gerador ↔ qualidade e devolve só o resultado consolidado | F7.5 |
| Raio de impacto de uma falha | cada coordenador supervisiona a própria subárvore (Árvore de Supervisão): a falha de um membro é tratada na célula e só sobe se a célula não resolver | F7.5 |

## F7.5 Redesenho hierárquico com AgentTool

A versão 2 segue a seção 2.4 do plano. O Tech Lead coordena 5 subordinados em vez de 10, e as células de Planejamento e de Engenharia resolvem o próprio trabalho e devolvem só o resultado consolidado.

```mermaid
flowchart TD
    TL["Tech Lead (v2)<br/>Agent Router na entrada, triagem, H1, H2, orçamento<br/>controlador do quadro com 5 fontes"]
    TL -->|AgentTool| LP["Líder de Planejamento<br/>(controlador da célula)"]
    TL -->|AgentTool| LE["Líder de Engenharia<br/>(laço de qualidade e consenso)"]
    TL -->|AgentTool| DOC["Documentação"]
    TL -->|AgentTool| AUD["Avaliador / Auditor"]
    TL -->|AgentTool| ENT["Entrega"]
    LP -->|AgentTool| REQ["Requisitos"]
    LP -->|AgentTool| ARQ["Arquiteto"]
    LP -->|AgentTool| EST["Estimador"]
    LE -->|AgentTool| GER["Gerador"]
    LE -->|AgentTool, em paralelo| REV["Revisor"]
    LE -->|AgentTool, em paralelo| QA["QA / Testes"]
    LE -->|AgentTool, em paralelo| SEG["Segurança"]
    WD["Watchdog (F7.3) em toda chamada AgentTool"] -.- TL
    WD -.- LP
    WD -.- LE
```

### As peças

- **AgentTool** (`fabrica_agentica/agentes/base/agent_tool.py`): um agente da fábrica como ferramenta LangChain (`BaseTool`).
  - Nome, descrição e **esquema de entrada vêm do Agent Card**: `skill` é restrita às skills que o cartão publica, mais a instrução, a fatia do quadro e a demanda.
  - O transporte é o do watchdog (F7.3), então o mesmo AgentTool chama o agente como subgrafo local ou por A2A.
  - `chamar(...)` devolve a resposta completa, para quem coordena por grafo. `invoke({...})` devolve o JSON, para um agente que chame ferramentas.
  - É o padrão de subagentes que a LangChain recomenda depois de descontinuar o `langgraph-supervisor`.
- **Coordenador de célula** (`fabrica_agentica/agentes/base/coordenador.py`), na prática a Árvore de Supervisão do cap. 5:
  - monta um sub-quadro só com as seções recebidas;
  - escolhe os membros com o mesmo controlador do Blackboard da F7.2;
  - chama cada membro por AgentTool;
  - repassa para cima as perguntas e os escalonamentos dos membros, como input-required dele mesmo;
  - não grava no quadro do Tech Lead: devolve as **escritas** que os membros fizeram, e o quadro do Tech Lead confere a permissão de cada uma, de modo que a autoria continua do especialista.
- **Líder de Planejamento** (`agentes/lider_planejamento/agente.py`): coordena Requisitos, Arquiteto e Estimador. O Estimador espera a arquitetura porque a lê.
- **Líder de Engenharia** (`agentes/lider_engenharia/agente.py`): coordena o Gerador e o portão de qualidade.
  - Revisor, QA e Segurança rodam em paralelo (Send), com o **mesmo consenso ponderado** e os mesmos portões objetivos da versão 1.
  - O laço de ajustes vai até o limite de iterações.
  - Ficando indeciso ou no limite, o escalonamento sobe ao Tech Lead, que pergunta à pessoa, e a resposta volta para a célula.
- **Tech Lead v2** (`construir_supervisor(hierarquico=True)`, assistant `tech_lead_hierarquico`, ou `FABRICA_ARQUITETURA=hierarquica`). Mantém a entrada e os portões humanos da versão 1: Agent Router, triagem, H1, H2, orçamento e consolidação. O controlador agora tem 5 fontes, e não há fan-out, consenso nem escalonamento de qualidade no topo.

### Versão 1 × versão 2

| | Versão 1 (`Command(goto)` para 10 especialistas) | Versão 2 (AgentTool para 5 subordinados) |
|---|---|---|
| Subordinados diretos do Tech Lead | 10 | 5, dois deles líderes de célula |
| Nós do grafo do Tech Lead | 24 | 16 |
| Laço Gerador ↔ qualidade, consenso e escalonamento | no Tech Lead | na célula de Engenharia |
| Decisões de rota do Tech Lead numa demanda entregue (demonstração, contando o "concluir") | 13, incluindo 2 rodadas de Gerador e qualidade | 8 |
| Falha de um membro de célula | encerra a demanda (v1 original) ou escala a falha do especialista (com F7.3) | a célula devolve o que ficou pronto e escala; a nova rodada **continua de onde parou** |
| Quem chama quem | nó do supervisor com o transporte direto | AgentTool com o esquema do Agent Card, em todos os níveis |
| Contexto do Tech Lead | pequeno (F7.4) | igual, porque os resultados continuam no quadro |
| Servidores no modo A2A | 2 (especialistas, supervisor) | 3 (especialistas, coordenadores, supervisor) |

**Por que o topo não é um LLM que chama ferramentas.** O padrão de subagentes da LangChain põe um LLM no Tech Lead escolhendo qual AgentTool chamar. A fase 6 mediu exatamente essa decisão: 69 escolhas de LLM, todas iguais à ordem do processo (F7.1). Por isso, os AgentTools são chamados pelo controlador do quadro, sem LLM, e os portões humanos continuam no grafo, onde não podem ser pulados. Como os AgentTools são ferramentas LangChain comuns, um agente com chamada de ferramentas pode usá-los sem mudança, se um dia o fluxo deixar de ser previsível.

### Verificação

- **Testes** (`tests/test_fase7_redesenho.py`, modo demonstração):
  - **ponta a ponta até a entrega:** o Tech Lead só vê os 5 subordinados, a autoria das seções é preservada e o consenso é da célula;
  - **orçamento:** o tempo de parede do coordenador não é contado duas vezes;
  - **laço de qualidade:** fica dentro da célula, com 2 rodadas, e não passa pelo Tech Lead;
  - **pergunta do Requisitos:** atravessa a célula nos dois sentidos;
  - **falha do Arquiteto:** a célula devolve a especificação pronta, e a nova rodada não chama o Requisitos de novo;
  - **AgentTool:** o esquema vem do Agent Card;
  - **projeto respondido na pergunta:** chega ao código nas duas versões (ver abaixo).
- **A2A entre três Agent Servers** (`scripts/demonstrar_hierarquia_a2a.py`, modo demonstração, `relatorio/etapa2/fase7_hierarquia_a2a.json`):
  - a pergunta do Requisitos sobe da :2024 à :2026 e à :2025, e a resposta desce;
  - o Tech Lead faz `lider_planejamento → H1 → lider_engenharia → documentacao → avaliador_auditor → H2`;
  - a célula de engenharia faz `gerador → qualidade → gerador → qualidade → concluir`;
  - H2 foi recusada de propósito, para não gravar no backlog real.

**Defeito que a demonstração revelou, presente também na versão 1.** Quando o projeto só chegava na resposta à pergunta do Requisitos, `tem_repositorio` continuava com o valor da classificação, quando ainda não havia projeto. A demanda nunca chegava ao Gerador. A correção (`_tem_repositorio`) vale para as duas versões e tem teste.
