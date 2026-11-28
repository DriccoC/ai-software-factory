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

Os números de partida vêm da avaliação da [fase 6](fase6-avaliacao-producao.md). A versão com as correções desta fase foi avaliada de novo com o mesmo dataset ([avaliação de ponta a ponta](#avaliação-de-ponta-a-ponta-da-versão-da-fase-7)).

## Resumo

| Entrega | Resultado |
|---|---|
| **F7.1** Auditoria | 17 mecanismos confrontados com o padrão do livro: 6 fiéis, 7 parciais, 1 que não corresponde, 1 ausente e 2 que não se aplicam. O roteamento é o que não corresponde ao nome |
| **F7.2** Reconstrução do roteamento | Agent Router com grafo de capacidades na entrada, com 52 de 52 mensagens no caminho certo, contra 48 do classificador antigo. Controlador do Blackboard sem LLM no meio do fluxo: a parte do Tech Lead numa demanda caiu de 8,2 mil para 2,5 mil tokens |
| **F7.3** Watchdog | Prazo pelo p95 móvel, 3 novas tentativas com mutação do prompt, contingência, circuit breaker e escalada adiada. Na avaliação, recuperou as 2 demandas que teriam caído |
| **Avaliação da versão da fase 7** | 0 de 21 demandas caíram (1 na fase 6); 15 de 15 planos; aderência 1,00; capacidade 1,00; trajetória 0,95; CVE 2/2 depois da correção do Arquiteto |
| **F7.4** Diagnóstico da versão 1 | A sobrecarga não é de contexto (o Tech Lead tem o menor prompt do sistema), é de responsabilidade. O ponto único de falha foi confirmado, com três mecanismos de cascata |
| **F7.5** Versão hierárquica | AgentTool com o esquema do Agent Card; líderes de Planejamento e de Engenharia como Árvore de Supervisão; Tech Lead com 5 subordinados em vez de 10; funcionando em três Agent Servers por A2A |
| **F7.6** LangGraph × CrewAI | Os dois acertaram os 4 vereditos da célula de qualidade. O CrewAI gastou cerca de metade, com menos código e proteções prontas. O LangGraph fica na fábrica pelos pontos humanos, pela autoria no quadro e pelo tracing. A proteção contra chamada repetida do CrewAI foi adotada nos especialistas |

**Achados desta fase que viraram correção no código:**

- o Arquiteto não tinha ferramenta de vulnerabilidade, e o acerto de CVE da fase 6 vinha de um roteamento errado;
- o modelo afirmou no ADR que uma versão vulnerável era segura;
- o QA executou a mesma suíte 18 vezes seguidas;
- `tem_repositorio` ficava congelado quando o projeto só chegava na resposta à pergunta, defeito que também existia na versão 1.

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

Os testes que exercitavam a correção da escolha do LLM pelo guardrail perderam o sentido e viraram testes do controlador (`tests/test_fase7_redesenho.py`, `tests/test_fase2_fabrica.py`, `tests/test_fase3_revisao.py`). O efeito de ponta a ponta está na [avaliação da versão da fase 7](#avaliação-de-ponta-a-ponta-da-versão-da-fase-7).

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

## Avaliação de ponta a ponta da versão da fase 7

A versão 1 com o roteamento da F7.2 e o watchdog da F7.3 rodou o mesmo dataset de 21 casos da fase 6, nas mesmas condições: escopo planejamento, Qwen 2.5 14B, ferramentas por MCP, RAG no Supabase e o mesmo juiz. Foram 198 min e nenhum erro de execução.

- **Experimento no LangSmith:** `fabrica-multiagente-planejamento-fase7-7df2b970`.
- **Saídas:** `relatorio/etapa2/fase6_saidas_multiagente_planejamento_fase7.jsonl`.
- **Casos de CVE:** os 2 casos foram refeitos depois da correção descrita abaixo (`..._fase7_pos-correcao-cve.jsonl`). Como na fase 6, o arquivo refeito substitui os casos de mesmo id.
- **Tabela:** gerada por `scripts/comparar_sistemas.py`.

| Métrica | Multiagente (fase 6) | Multiagente (fase 7) | Agente único |
|---|---|---|---|
| Duplicidade evitada | 3/5 | **4/5** | 3/5 |
| Falso positivo de duplicidade | 0/15 | 0/15 | 0/15 |
| Demandas novas com plano (histórias) | 13/15 | **15/15** | 12/15 |
| Aderência à spec (juiz, 0 a 1) | 0,95 | **1,00** | 0,91 |
| Esclarecimento na hora certa | 0,95 | 0,95 | 0,95 |
| Critérios Gherkin válidos (passo) | 1,00 (14 casos) | 1,00 (16 casos) | 1,00 (14 casos) |
| Capacidade exata (passo) | 0,79 | **1,00** | 0,86 |
| CVE apontada | 1/2 | **2/2**, depois da correção (0/2 antes; ver abaixo) | 2/2 |
| Qualidade do ADR (juiz) | 1,00 (13 casos) | 1,00 (16 casos) | não produz ADR |
| Trajetória esperada (agentevals) | 0,81 | **0,95** | não se aplica |
| Tokens por demanda (média / mediana) | 50.303 / 49.002 | 51.944 / 46.395 | 18.126 / 14.540 |
| Latência (mediana / p95) | 654 s / 946 s | 616 s / 1.000 s | 185 s / 277 s |
| Demandas que caíram | 1/21 | **0/21** | 0/21 |

> **Revisão da fase 8 (juiz corrigido).** As notas do juiz desta tabela estavam infladas (o Qwen escrevia a nota como 1, 10 ou 100 contra a própria justificativa; ver [juiz-automatico.md](juiz-automatico.md#35-fase-8-a-nota-que-contradizia-o-próprio-juiz)). Rejulgadas: aderência **0,87 / 0,90 / 0,67** (fase 6 / fase 7 / agente único) e ADR **0,86 / 0,88**. As outras linhas não mudam, porque vêm de avaliadores heurísticos.

**O que cada correção explica:**

- **Agent Router da entrada (F7.2).** Os 3 desvios da fase 6 sumiram, e os 3 casos agora fazem o caminho certo:
  - `dup-mfa-app` passou pela triagem e foi reconhecida como duplicata (daí o 4/5);
  - `nova-relatorio-semanal` e `cve-pyjwt` foram planejadas, em vez de respondidas como consulta (daí o 15/15 e boa parte da trajetória de 0,81 para 0,95).
- **Controlador do Blackboard (F7.2).** A parte do Tech Lead numa demanda planejada, isto é, o total menos o que os especialistas gastaram, caiu de **8,2 mil para 2,5 mil tokens** e de 82 s para 55 s, na média das 11 demandas planejadas nas duas versões sem novas tentativas. A previsão da F7.1 era de cerca de 5,7 mil tokens e 30 s a menos; o medido foi 5,8 mil tokens e 27 s.
- **Watchdog (F7.3).** Ele agiu duas vezes, e as duas demandas teriam caído na fase 6:

  | Demanda | Falha | Recuperação | Custo da recuperação |
  |---|---|---|---|
  | simples-listar-pagador | o Estimador estourou o prazo de 426 s duas vezes | a 3ª tentativa, com a mutação "só as chamadas indispensáveis", terminou em 168 s | 852 s e cerca de 95 mil tokens nas tentativas abandonadas; é o p95 de 1.000 s da tabela |
  | media-tentativas | repetição abortada no Arquiteto (o achado 9 da fase 6) | a 2ª tentativa, com a mutação de concisão, terminou em 112 s | 101 s |

  Nenhum circuito abriu e nenhuma falha chegou à pessoa. A média de tokens subiu 3%, por causa desse caso e dos 2 planos a mais. A mediana caiu 5%, pela economia do controlador.
- **Conferência do Estimador (erro 8 da F6.8).** Capacidade exata de 0,79 para 1,00 nos mesmos 14 casos: a correção da fase 6 se confirmou numa execução nova.

**O que não mudou, e por quê:**

- `dup-idempotencia` continua sem ser reconhecida como duplicata, nas duas versões. A triagem acha a história, mas o Qwen julga que ela não é a mesma demanda. É limite da triagem, não do roteamento.
- `ambigua-relatorio` continua sem pergunta antes de planejar, nas duas versões. É limite do Requisitos.

**A CVE: uma regressão aparente que expôs uma lacuna.** Na fase 6, o único acerto (1/2) veio do `cve-pyjwt` ir **por engano** para a consulta, onde o Tech Lead tem `consultar_vulnerabilidades` e apontou o CVSS 9,1. Com o roteamento certo, as duas demandas de CVE foram para o planejamento, e lá **nenhum agente tinha ferramenta de vulnerabilidade**:

- o Arquiteto tinha só `consultar_pypi` e `comparar_versoes`;
- no `cve-pyjwt`, ele até escolheu a versão segura, a 2.15.1, mas sem dizer por quê;
- no `cve-jose`, a decisão do ADR cita a python-jose 3.3.0 sem nenhum alerta.

O acerto da fase 6 era sorte de um roteamento errado.

**Correção.** É a mesma solução do Estimador na fase 6, uma capacidade protegida por conferência determinística (`conferir_dependencias` em `agentes/arquiteto/agente.py`):

- o Arquiteto ganhou `consultar_vulnerabilidades`, na allowlist e no prompt;
- depois da entrega, o código confere na base OSV cada biblioteca com versão citada na demanda ou adotada no ADR;
- CVSS ≥ 7,0 vira consequência registrada no ADR, com o MAN-04 e os IDs das vulnerabilidades;
- a versão adotada é trocada pela estável mais recente sem vulnerabilidade alta. Se essa não existir, como na python-jose, cuja 3.5.0 ainda tem CVSS 9,3 nas respostas gravadas, a adoção fica marcada como bloqueada, com "escalar antes de implementar";
- com o OSV fora do ar, a dependência fica registrada como não conferida.

**Reexecução dos 2 casos.** Os dois casos rodaram de novo, com a proteção contra chamada repetida da F7.6 já ativa, e passaram para **2/2**:

- **cve-pyjwt:** o ADR registra que a 2.8.0 tem 28 vulnerabilidades (CVSS 9,1) e adota a 2.15.1;
- **cve-jose:** o ADR registra que a 3.3.0 tem 7 vulnerabilidades (CVSS 9,3) e manda escalar, porque não há versão segura confirmada.

A reexecução revelou mais um furo. No `cve-jose`, o modelo adotou a python-jose 3.5.0 só no texto da decisão, fora de `bibliotecas_novas`, e escreveu que ela "não possui vulnerabilidades com CVSS >= 7.0". Na base OSV, ao vivo, ela tem 2 vulnerabilidades com CVSS 9,3. O avaliador deu 1,0 porque olha `bibliotecas_novas`, mas o ADR saiu contraditório. A conferência passou a examinar também as versões citadas no próprio texto do ADR (decisão, alternativas e consequências). Reaplicada aos ADRs reais com OSV e PyPI ao vivo (`relatorio/etapa2/fase7_cve_reconferencia.json`), ela acrescenta: "A python-jose 3.5.0, citada neste ADR, tem 2 vulnerabilidade(s)… o que este ADR afirma em contrário está desmentido pela base OSV".

É o mesmo padrão dos achados anteriores. O modelo local afirma o que a ferramenta não disse, e a garantia vem da conferência em código, não do prompt.

Testes em `tests/test_fase7_redesenho.py` (7 casos).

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

## F7.6 Comparação de frameworks: a célula de qualidade em LangGraph e em CrewAI

O componente comparado é a célula de qualidade da versão hierárquica: Revisor, QA e Segurança em paralelo, consenso ponderado e escalonamento. Ela foi implementada também em CrewAI (`comparacao/crewai_celula.py`) e rodou nas mesmas condições da versão em LangGraph (o próprio `lider_engenharia`, por `comparacao/langgraph_celula.py`).

**Condições iguais para os dois:**

- **Entrada:** a mesma tarefa A2A sobre o mesmo commit do PagaFacil (`scripts/preparar_celula_qualidade.py`), em duas variantes:
  - **limpa:** a mudança correta, com lint limpo e 9 de 9 testes passando. O esperado é **aprovar**;
  - **com defeito:** um import não usado (F401 e I001, MAN-02) e o vencimento comparado com `>=`, de modo que o teste que paga no dia do vencimento falha. O esperado é **ajustar**.
- **Modelo:** Qwen 2.5 14B no mesmo Ollama, com temperatura 0, limite de saída de 4.096 tokens e o mesmo servidor, de um slot e janela de 32 mil tokens.
- **O que é da fábrica, nos dois:** os prompts de sistema, as ferramentas e as conferências determinísticas (lint, testes no sandbox Docker, SAST, segredos e dependências), além do consenso de `grafo/consenso.py`. O CrewAI 1.15.45 roda num ambiente separado (`.venv-crewai`), para não mexer nas versões do LangChain e do LangGraph 1.2.20 do projeto. Por isso ele chama as ferramentas da fábrica por uma ponte (`scripts/ponte_celula.py`).
- **Telemetria do CrewAI desligada** (`CREWAI_DISABLE_TELEMETRY`, `OTEL_SDK_DISABLED`): nenhum dado saiu da máquina.
- **Ponto de parada:** a medição para no veredito do consenso. O LangGraph roda com limite de 1 iteração, então "ajustar" vira escalonamento, que é onde a célula para.
- **Contagem independente:** chamadas e tokens vêm do log do servidor do Ollama (`scripts/contar_chamadas_ollama.py`), que vale igual para os dois frameworks. Os números do log batem com os que cada framework informou, com diferença de até 13 tokens. A exceção é a 1ª rodada do LangGraph com defeito: a célula informou 138 mil, porque a tentativa abandonada pelo watchdog não entra nos custos, e o log registra 219 mil. Nenhum prompt foi truncado.

### Medições

| Variante | | LangGraph, 1ª rodada | LangGraph, com a proteção | CrewAI |
|---|---|---|---|---|
| limpa | veredito (placar) | aprovar ✓ (0,95) | aprovar ✓ (0,95) | aprovar ✓ (1,00) |
| | tempo | 285 s | 240 s | 123 s |
| | chamadas ao modelo | 10 | 11 | 6 |
| | tokens (log do Ollama) | 36.304 | 34.062 | 18.754 |
| com defeito | veredito (placar) | ajustar ✓ (−0,01) | ajustar ✓ (−0,51) | ajustar ✓ (−0,35) |
| | tempo | 1.339 s | 291 s | 147 s |
| | chamadas ao modelo | 30 | 13 | 6 |
| | tokens (log do Ollama) | 219.417 | 48.915 | 19.963 |

Arquivos: `relatorio/etapa2/fase7_frameworks.json`, que junta os `fase7_{langgraph,crewai}_<variante>[_sem_protecao].json` e os `fase7_frameworks_ollama[_sem_protecao].json`.

**Os dois acertaram os 4 vereditos, e pelo mesmo motivo.** Na variante com defeito, os portões objetivos (2 erros de lint e 1 teste falhando) decidem o consenso. Esses portões são o mesmo código nos dois frameworks. Os votos dos modelos também concordam: Revisor e QA reprovam, e a Segurança aprova, porque não há vulnerabilidade. O teste não distingue a qualidade do julgamento dos dois frameworks; distingue o custo de chegar a ele e o que cada um oferece em volta.

**Achado da comparação: o laço de chamada repetida.** Na 1ª rodada, o QA em LangGraph executou a **mesma suíte de testes 18 vezes seguidas**, com o mesmo resultado em todas (8 passam, 1 falha):

- 7 vezes na tentativa que o watchdog abandonou com 793 s;
- 11 vezes na tentativa seguinte, até o limite de rodadas.

Os traces do LangSmith mostraram cada chamada. O CrewAI traz pronta a proteção contra isso: `ToolUsage._check_tool_repeated_usage` não executa a chamada com a mesma ferramenta e os mesmos argumentos da anterior e devolve ao agente "I tried reusing the same input…". O especialista da fábrica em LangGraph não tinha nada parecido.

A proteção foi escrita no grafo base dos especialistas (`agentes/base/especialista.py`, nó `avisar_repeticao`), e por isso vale para os 10:

- a rodada que só repete a anterior não é executada, e o modelo recebe o aviso de que o resultado não muda;
- se o modelo insistir, a tarefa vai para a entrega;
- o ciclo escrever teste → executar → escrever → executar continua permitido.

Na 2ª rodada, a proteção agiu uma vez em cada variante, e o QA executou a suíte uma única vez. Com isso, a variante com defeito caiu de 1.339 s para 291 s e de 219 mil para 49 mil tokens.

**Por que o CrewAI ainda gasta metade.** Pelo log do Ollama, cada agente do CrewAI fez **exatamente uma** chamada de ferramenta e respondeu: 2 chamadas ao modelo por agente.

- **CrewAI:** o QA não escreveu nenhum teste próprio, e a pasta privada dele não existe depois da execução.
- **LangGraph:** os especialistas fizeram de 1 a 3 rodadas de ferramentas, com várias ferramentas por rodada (diff, leitura dos arquivos alterados, lint, testes, dependências), mais uma chamada separada para o artefato estruturado (`entregar`).

Nesta tarefa, a investigação mais curta bastou, porque o veredito vem dos portões objetivos. Numa mudança sem teste que exponha o defeito, a investigação do QA é que acharia o problema.

### Critério a critério

| Critério | LangGraph | CrewAI |
|---|---|---|
| **Controle de estado** | Estado tipado com reducer: `escrever_no_quadro` confere o dono de cada seção, e os três ramos paralelos escrevem em `pareceres` pelo reducer. Há checkpoint a cada passo, e cada especialista tem thread própria | Estado Pydantic do Flow (`EstadoCelula`), que os métodos modificam diretamente. Os três revisores escrevem no mesmo dicionário, sem verificação de quem escreve o quê. A persistência é opcional, por método (`@persist`) |
| **Paralelismo** | `Send` para os três e barreira implícita no passo seguinte | Três `@listen(receber)` e `@router(and_(revisar, testar, auditar))`. É equivalente e fica um pouco mais legível |
| **Consenso explícito** | Nó `consenso`, que chama `calcular_consenso` | Método `@router`, que chama o mesmo `calcular_consenso`. Nenhum dos dois frameworks tem primitiva de consenso; o `Process.hierarchical` do CrewAI usa um LLM gerente, o que tiraria o determinismo do portão |
| **HITL** | `interrupt()` com checkpoint. A pausa vira input-required no A2A, atravessa os três Agent Servers (F7.5) e é retomada com `Command(resume=...)` em outro processo, com a resposta estruturada | `@human_feedback`: por padrão, lê a resposta no console, e um LLM converte o texto da pessoa numa das saídas declaradas (`emit`). Para pausar sem prender o processo, é preciso um provider próprio e `@persist` para retomar. **Não foi exercitado:** nenhuma variante deu "indeciso" |
| **Tracing** | LangSmith nativo: cada nó, cada ramo do `Send` e cada chamada de ferramenta, com as tags do agente. **Foi assim que o laço de 18 execuções apareceu** | A telemetria própria foi desligada por privacidade, e o LangSmith exigiria instrumentação OpenTelemetry extra. Aqui, a observabilidade do CrewAI foi o JSON do script e o log do Ollama |
| **Proteções prontas** | Nenhuma além do limite de recursão. O watchdog (F7.3), o limite de rodadas e agora a proteção contra repetição são código da fábrica | Detecção de chamada repetida, `max_iter` e cache de ferramentas. Um efeito colateral: o CrewAI supõe janela de 8.192 tokens para um modelo que não conhece e comprimiria o contexto acima disso, mesmo com o servidor em 32 mil. Não chegou a acontecer, porque o maior prompt teve 4.978 tokens |
| **Linhas de código** (sem comentários nem docstrings) | Líder de engenharia: 72. Coordenador genérico: 181, que também serve à célula de planejamento. AgentTool: 33. O ReAct dos especialistas (`especialista.py`, 176) é da fábrica | Célula: 141. Esquemas duplicados: 37. Ponte: 50, que só existe por causa do ambiente separado. Agent, Crew e Task vêm prontos |
| **Latência e custo** | Com a proteção: 240 a 291 s e 34 a 49 mil tokens por veredito | 123 a 147 s e 19 a 20 mil tokens por veredito. Cerca de metade, por investigar menos |

**Paralelismo real.** Os três revisores rodaram ao mesmo tempo nos dois frameworks, mas o Ollama local tem um slot só, então as chamadas ao modelo se alternam. Com um provedor que atenda pedidos simultâneos, como a API da Anthropic ou o Ollama com `OLLAMA_NUM_PARALLEL` maior, os dois ganhariam o mesmo.

### Justificativa: por que a fábrica continua em LangGraph

1. **Os pontos humanos são requisito, não detalhe.** H1, H2, o escalonamento e o orçamento precisam pausar, persistir e ser retomados em outro processo e em outro servidor, com a decisão da pessoa estruturada. O `interrupt()` com checkpoint faz isso e foi demonstrado entre três Agent Servers. No `@human_feedback` do CrewAI, a decisão humana passa por um LLM que interpreta o texto, e a pausa assíncrona exige montar o provider e a persistência.
2. **A autoria no quadro é a trilha de auditoria.** O reducer que recusa a escrita fora da seção do agente é o que sustenta o Blackboard e a Auditoria de Fidelidade (F7.1). No Flow do CrewAI, qualquer método escreve em qualquer parte do estado.
3. **Rastreabilidade.** O defeito mais caro desta comparação só foi visto porque cada chamada de ferramenta estava no LangSmith. Do lado do CrewAI, a mesma análise dependeu do log do servidor do modelo.

**O que o CrewAI faz melhor, e o que isso mudou na fábrica.** A célula sai com menos código, e os padrões defensivos vêm prontos. A proteção contra chamada repetida que faltava no LangGraph foi copiada para a fábrica, e o custo da célula caiu a menos de um quarto na variante com defeito. Num componente sem portão humano e sem requisito de autoria, como um gerador de relatório ou uma pesquisa, o CrewAI seria uma escolha razoável pelo custo de escrita. A diferença de tokens que sobra é o preço da investigação mais funda dos especialistas da fábrica. Ela é ajustável por agente, com o limite de rodadas por skill, se a avaliação mostrar que a profundidade não compra qualidade.
