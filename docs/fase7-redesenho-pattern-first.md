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
