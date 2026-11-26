# Projeto da Disciplina [Obrigatório]

Olá, Adriano.

Chegamos ao momento mais importante! Você veio, ao longo das aulas, se preparando e agora chegou a hora do seu Projeto de Disciplina.

Em **Criação de Agentes Cognitivos com LangChain** você construiu um agente único, funcional, com raciocínio, ferramentas, memória e um ciclo de avaliação documentado. Esta disciplina parte exatamente daí. O mercado de engenharia de IA hoje não para em um agente isolado: sistemas de automação corporativa, pipelines de pesquisa e relatório, e fluxos cognitivos distribuídos exigem vários agentes especializados coordenados entre si, com estado explícito, protocolos de comunicação e infraestrutura de produção real. É esse salto, de um componente bem construído para um sistema que orquestra vários componentes, que separa quem sabe montar um agente de quem projeta arquiteturas multiagente para produção.

Este projeto não é uma disciplina nova começando do zero: é a continuação direta do que você construiu antes. Você vai reimplementar o raciocínio do seu agente como um grafo de estado explícito com LangGraph, compor esse agente com outros agentes especializados sob uma arquitetura de coordenação, endurecer o sistema resultante com protocolos de interoperabilidade, confiabilidade e governança ética, levá-lo à produção com testes e monitoramento reais e, por fim, revisitar toda a arquitetura à luz de padrões consolidados da literatura, redesenhando o que for necessário. Cada aula assume o que já foi construído nas anteriores.

> ### Uso de IAs: Sinal Verde 🟢
>
> Neste trabalho, os alunos são incentivados a explorar o uso de ferramentas baseadas em IA para concluir as tarefas. Todas as fontes, incluindo ferramentas de IA, devem ser devidamente citadas. O uso de IA sem a devida citação será considerado má conduta acadêmica e estará sujeito à aplicação do código disciplinar. Observe que os resultados da IA podem ser tendenciosos e imprecisos. É sua responsabilidade garantir que as informações que você usa da IA sejam precisas. Aprender como usar ferramentas baseadas em IA de maneira cuidadosa e estratégica contribui para o desenvolvimento das habilidades, refinamento de seu trabalho e prepara o aluno para sua futura carreira.

---

## Introdução

Um `AgentExecutor` do LangChain esconde o ciclo de raciocínio dentro de um loop fixo da própria biblioteca: você configura o agente e ele decide internamente, mas você não enxerga nem controla explicitamente cada passo do estado. O LangGraph existe porque, a partir de um certo ponto de complexidade, esse controle explícito deixa de ser opcional: um grafo de estado com nós e arestas condicionais permite pausar, inspecionar, retomar e, principalmente, compor várias unidades de raciocínio sob a mesma linguagem de orquestração. É por isso que todo o LangGraph pertence a esta disciplina, do fundamento de um único agente até a composição multiagente: é o mesmo modelo de grafo, seja orquestrando um agente ou vários.

Um praticante recorre a múltiplos agentes coordenados quando a tarefa genuinamente se decompõe em papéis distintos (um agente que pesquisa e outro que redige, um agente que propõe e outro que audita) ou quando o problema se beneficia de um mecanismo de checagem cruzada entre agentes independentes. Adicionar agentes por adicionar, sem que a tarefa exija divisão de responsabilidade, produz complexidade sem ganho real: parte do trabalho de quem projeta esses sistemas é reconhecer quando a coordenação multiagente resolve algo que um único agente bem construído não resolveria sozinho.

Neste projeto, seu papel é o de arquiteto responsável por levar o agente que você já tem a um sistema multiagente avaliável e pronto para produção. Você não escolhe um domínio novo: continua o mesmo domínio de Criação de Agentes Cognitivos com LangChain, agora decompondo o problema em papéis especializados sempre que isso fizer sentido técnico, e justificando cada decisão de topologia (supervisor, workflow em rede, hierárquico, entre outros) com base no próprio problema, não em preferência por sofisticação.

O agente único que você trouxe de Criação de Agentes Cognitivos com LangChain é o ponto de partida funcional e conceitual de tudo que vem a seguir: ele será reescrito como grafo antes de ser composto com outros agentes. Pipelines de RAG e memória vetorial, quando o seu domínio já os utiliza, continuam entrando no sistema como componentes prontos, ferramentas ou nós do grafo; a mecânica de indexação e recuperação em si já foi ensinada em outro bloco do curso e não é reconstruída aqui.

---

## Do Agente ao Grafo: Reimplementando o Raciocínio como StateGraph

Antes de compor múltiplos agentes, você precisa de uma unidade sólida para compor. Você começa reescrevendo o agente que trouxe de Criação de Agentes Cognitivos com LangChain como um grafo de estado explícito, o pré-requisito estrutural para tudo que vem depois: os construtos multiagente do LangGraph (subgraphs, supervisores) assumem que cada agente que participa da coordenação já é, ele mesmo, um `StateGraph`.

Comece pela estrutura. Construa um grafo com estado usando `StateGraph`, nós e arestas que reproduzam os passos de raciocínio já existentes no seu agente, e substitua a memória de sessão única por persistência real entre execuções com checkpointer e threads, de forma que uma mesma conversa possa ser retomada depois de interrompida. Gerencie o histórico de mensagens do grafo com técnicas de trimming, filtering ou merging, para que o crescimento da conversa não estoure a janela de contexto do modelo. Antes de reconstruir o loop de raciocínio propriamente dito, classifique a arquitetura do seu grafo dentro do espectro LLM Call, Chain ou Router, e justifique em que ponto desse espectro o seu agente se encontra hoje.

Com a base estrutural pronta, reconstrua o ciclo ReAct que você já tinha, agora como grafo, usando `ToolNode` e `tools_condition` para alternar entre raciocínio e ação por meio de arestas condicionais, em vez do loop interno do `AgentExecutor`. Se o número de ferramentas do seu agente crescer, fixe a ordem de chamada quando isso reduzir latência de forma mensurável, ou implemente pré-seleção dinâmica de ferramentas via busca semântica quando o conjunto for grande demais para listar tudo em todo prompt. Por fim, implemente pelo menos uma arquitetura de raciocínio alternativa ao ReAct, Reflexion para refinamento iterativo do que o agente gera ou Plan-and-Execute como alternativa de planejamento explícito, e compare o resultado com o ReAct reconstruído, justificando qual arquitetura se encaixa melhor no seu domínio.

> **O que deve ser evidenciado:** o agente reconstruído como `StateGraph` funcional, com persistência de estado entre execuções e o ciclo ReAct operando via `ToolNode`/`tools_condition`, além de pelo menos uma arquitetura alternativa de raciocínio implementada e comparada com justificativa escrita.

---

## Composição Multiagente na Prática: Supervisor, Workflows e Coordenação

Com um agente sólido expresso como grafo, chegou a hora de decompor. Você identifica pelo menos um papel especializado que se beneficia de separação (pesquisa, redação, validação, ou outra divisão real do seu domínio) e compõe um segundo agente para assumir esse papel, coordenado pelo primeiro.

Implemente uma arquitetura supervisor com subgraphs no LangGraph, em que o agente principal delega tarefas a pelo menos um agente especializado e compõe o resultado de volta. Escolha e implemente pelo menos um dos cinco padrões de workflow multiagente descritos na literatura da disciplina (rede, reflexão, sequencial, hierárquico ou híbrido) para estruturar essa coordenação, e não decida essa escolha no vácuo: compare o LangGraph com pelo menos um outro orquestrador multiagente do mercado (AutoGen, TaskWeaver ou OpenAI Agents SDK) por critérios objetivos e justifique a permanência no LangGraph para o seu sistema. Estruture um protocolo de cooperação explícito entre os agentes, definindo o que é memória compartilhada e o que permanece privado a cada agente, e conclua esta etapa com um mecanismo que comprove que a coordenação realmente muda o resultado: implemente um ciclo de verificação cruzada entre dois agentes (por exemplo, um agente que gera e outro que testa) ou avalie um cenário de roteamento supervisionado de ponta a ponta no seu próprio domínio.

> **O que deve ser evidenciado:** o sistema multiagente funcionando com o supervisor delegando a pelo menos um agente especializado e compondo o resultado de volta, a escolha do orquestrador justificada por critérios objetivos, e o mecanismo de cooperação ou verificação cruzada demonstrado em uma execução real.

---

## Interoperabilidade, Confiabilidade e Governança Ética em Sistemas Multiagente

O sistema já coordena agentes, mas dois riscos específicos de sistemas multiagente ainda não foram endereçados: como os agentes trocam informação de forma confiável e estruturada, e se a autonomia distribuída entre eles é segura e passível de responsabilização. É isso que você resolve a seguir.

Estruture pelo menos uma troca de mensagens entre agentes seguindo as convenções do protocolo A2A (cartões de agente, negociação assíncrona de tarefas), mesmo que a troca ocorra apenas entre agentes do seu próprio sistema, e avalie, para o seu domínio, se um protocolo de transação econômica como o ACP se aplicaria a alguma interação entre agentes, justificando por escrito a conclusão, seja ela positiva ou negativa. Garanta que a saída do sistema seja estruturada e, quando fizer sentido para a experiência do usuário, transmitida em streaming ao longo do fluxo multiagente, não apenas como um bloco de texto final. Projete pelo menos um ponto de checkpoint humano no fluxo usando as modalidades de interrupt, authorize e resume, de forma que uma pessoa real possa aprovar, rejeitar ou editar uma decisão do sistema no meio da execução, e defina uma estratégia explícita para lidar com requisições concorrentes ou sobrepostas (double-texting), decidindo se o sistema rejeita, enfileira, interrompe ou reverte a execução em andamento.

Por fim, aplique guardrails éticos e de segurança concretos ao sistema, restrições preemptivas de design, monitores em tempo real, mecanismos de fallback humano, e avalie especificamente os riscos do seu sistema em relação a autonomia versus controle humano, potencial de decepção entre agentes ou em relação ao usuário, e quem seria responsabilizado quando um agente agir de forma inesperada. Essa avaliação precisa ser uma análise escrita ligada ao comportamento real do seu sistema, não uma declaração de princípios genérica.

> **O que deve ser evidenciado:** pelo menos um checkpoint humano exercitado em uma execução real do sistema, e uma avaliação de riscos e guardrails específica para os pontos de falha identificados no próprio sistema.

---

## Infraestrutura de Produção, Testes e Monitoramento

O sistema já se comporta como esperado em desenvolvimento. Agora você fecha o ciclo levando-o à produção, com implantação, testes sistemáticos e monitoramento reais, não apenas um notebook que roda uma vez com sucesso.

Configure o deployment do sistema, ou de uma fatia representativa dele, com LangServe ou via LangGraph Platform, usando assistants, threads e runs quando aplicável ao seu domínio. Se o seu sistema depende de recuperação de conhecimento, estruture um vector store de produção com Supabase e PGVector em vez de um índice local em memória, e instrumente todo o sistema com observabilidade via LangSmith. Construa datasets e avaliadores adequados a um sistema multiagente, não a um agente isolado, escolhendo entre avaliadores humanos, heurísticos ou LLM-as-judge conforme o critério que estiver testando, e avalie a performance do sistema em mais de uma granularidade: por resposta final, por passo individual e por trajetória completa, já que um sistema multiagente pode falhar exatamente na transição entre agentes mesmo quando cada um funciona bem isoladamente. Feche esta etapa monitorando o sistema em produção com tracing, e diagnostique e corrija pelo menos um erro real encontrado dessa forma, não um erro hipotético descrito em texto.

> **O que deve ser evidenciado:** o sistema implantado ou pronto para implantação e instrumentado com LangSmith, um dataset de avaliação com resultados em mais de uma granularidade, e pelo menos um erro real diagnosticado e corrigido com evidência de tracing.

---

## Síntese Pattern-First: Redesenho Arquitetural Fundamentado na Literatura

Você fecha o projeto com um movimento diferente dos anteriores: em vez de adicionar uma capacidade nova, você revisita tudo o que construiu e avalia se a estrutura de coordenação real do seu sistema corresponde aos padrões arquiteturais consolidados da literatura, corrigindo o que não corresponder.

Para cada decisão de coordenação que você tomou ao longo do projeto (como as tarefas são roteadas, como um agente delega para outro, como o estado é compartilhado, como uma divergência entre agentes é resolvida), nomeie explicitamente a qual dos padrões catalogados ela corresponde: Agent Router, Supervisor, Swarm, Blackboard, Contract-Net ou Consenso. Onde encontrar um descompasso genuíno, por exemplo um roteamento que na prática é um `if/else` disfarçado em vez de um Agent Router de fato, ou um estado compartilhado que nunca funcionou como um Blackboard real, reconstrua essa parte do sistema para que ela implemente o padrão nomeado de forma correta. Introduza um mecanismo de consenso ponderado em pelo menos um ponto do sistema onde dois ou mais agentes podem genuinamente divergir, com um critério documentado de como a divergência é resolvida.

Adicione uma camada de resiliência ou auditoria ao sistema final: implemente um agente auditor aplicando o padrão Instruction Fidelity Auditing para checar se as saídas do sistema respeitam as instruções originais, ou aplique o padrão Watchdog Timeout com retry adaptativo para recuperar chamadas de agente que travam ou falham. Em seguida, trate a versão do sistema anterior a este redesenho como se fosse um agente monolítico: diagnostique suas limitações arquiteturais reais (sobrecarga cognitiva concentrada em um único ponto, ponto único de falha) e redesenhe-o explicitamente como um sistema hierárquico, encapsulando os agentes especializados como `AgentTool`. Por fim, elabore a arquitetura pattern-first resultante comparando pelo menos um componente representativo do sistema em duas implementações de frameworks diferentes, por exemplo LangGraph e CrewAI, amarrando a escolha de framework à maturidade de design alcançada até aqui.

> **O que deve ser evidenciado:** uma auditoria escrita nomeando o padrão correspondente a cada mecanismo de coordenação do sistema, pelo menos uma parte reconstruída para corresponder de fato ao padrão nomeado, o redesenho hierárquico com `AgentTool` concluído, e uma comparação de frameworks para pelo menos um componente, justificada por escrito.

---

## Entregáveis

*Descreva os entregáveis finais que você deve submeter. Seja específico sobre formato e conteúdo.*

### 1. Código / Notebook completo

- Funcional, organizado, reprodutível;
- Todos os notebooks ou scripts necessários para reproduzir cada resultado do projeto, da reimplementação do agente como `StateGraph` ao redesenho hierárquico pattern-first final, sem dependências ocultas;
- Se o projeto envolve APIs ou credenciais, forneça alternativas dummy funcionais para avaliação do professor.

### 2. Relatório técnico (PDF)

Documento estruturado cobrindo:

- Caracterização do domínio e da decomposição multiagente escolhida
- Decisões técnicas e sua justificativa, aula a aula, da reconstrução do grafo ao redesenho pattern-first
- Resultados da avaliação (LangSmith em múltiplas granularidades, erro de produção diagnosticado) e análise comparativa
- Limitações e possíveis melhorias
- Evidência de execução (screenshots, logs, saídas do LangSmith)

Nomeie o arquivo seguindo o padrão: `nome_sobrenome_ai-agents_langgraph-multiagent.pdf`

### 3. Registro de Avaliação e Monitoramento no LangSmith

O dataset de avaliação, os avaliadores escolhidos e o relatório de performance do sistema multiagente em mais de uma granularidade (resposta, passo, trajetória), além da evidência de tracing do erro de produção diagnosticado e corrigido na infraestrutura de produção.

### 4. Vídeo de Demonstração do Sistema Multiagente em Execução

Uma gravação em vídeo mostrando o sistema multiagente em execução, pela interface de linha de comando ou pela interface Streamlit, à sua escolha. O vídeo precisa mostrar uma coordenação real entre agentes, não roteirizada ou narrada em texto:

- pelo menos um momento em que um supervisor ou router delega uma tarefa a um agente especializado e o resultado é composto de volta, e
- pelo menos uma evidência do mecanismo de produção ou confiabilidade implementado (um checkpoint humano sendo exercitado, um guardrail sendo acionado, o watchdog/retry recuperando uma chamada, ou o agente auditor sinalizando um problema).

> **Importante:** Código funcional, isoladamente, não é suficiente. A avaliação considera a qualidade da análise, a coerência das decisões técnicas e a capacidade de justificar escolhas.

---

## Orientações para Defesa do Trabalho em Vídeo

- **Utilize uma ferramenta adequada:** É preciso que apareça a tela com seu trabalho e a imagem da sua webcam. Uma sugestão de ferramenta gratuita online para estudantes é o Loom. Caso prefira, existe também a opção de baixar a ferramenta OBS, dentre outras.
- **Escolha um local adequado:** Grave em um ambiente calmo, sem ruídos ou distrações, para garantir boa qualidade de áudio e foco durante a defesa.
- **Webcam ligada:** Certifique-se de que a webcam esteja ativada, com boa iluminação e enquadrando você de forma clara e centralizada.
- **Revise o vídeo:** Assista a gravação para verificar se o vídeo e o áudio estão bons.
- **Salve o vídeo no Google Drive:** Após a gravação, faça o upload do arquivo para o seu Google Drive de aluno Infnet.
- **Altere as permissões de acesso:** Configure o compartilhamento do vídeo para "qualquer pessoa com o link" poder visualizar. Copie o link gerado e envie conforme as instruções da atividade.

---

## Status da entrega

Esta tarefa aceitará envios a partir de **segunda, 14 dez 2026, 07:00**.

| Campo | Valor |
|---|---|
| Número da tentativa | Esta é a tentativa 1 (2 tentativas permitidas). |
| Status da entrega | Nenhuma tentativa |
| Status da avaliação | Não avaliado |
| Data de entrega | **segunda, 14 dez 2026, 23:59** |
| Tempo restante | 25 dias 13 horas |

---

## Rubrica

*Template de Rubrica para ser utilizado com a extensão Rubricator.*

Cada item é avaliado em dois níveis: **Não demonstrou o item de rubrica** / **Demonstrou o item de rubrica**.

### 1. Construir agentes individuais como grafos de estado com LangGraph

- [ ] O aluno construiu um grafo com estado usando `StateGraph`, nodes e edges reproduzindo o raciocínio do agente construído em Criação de Agentes Cognitivos com LangChain?
- [ ] O aluno persistiu o estado do agente entre execuções com checkpointer e threads?
- [ ] O aluno gerenciou o histórico de mensagens do grafo com técnicas de trimming, filtering ou merging?
- [ ] O aluno classificou a arquitetura do grafo entre LLM Call, Chain e Router, justificando a posição do próprio agente nesse espectro?
- [ ] O aluno reconstruiu o ciclo de raciocínio ReAct no LangGraph com `ToolNode` e `tools_condition`?
- [ ] O aluno implementou pelo menos uma arquitetura alternativa de raciocínio (Reflexion ou Plan-and-Execute) e a comparou com o ReAct, justificando qual se encaixa melhor no domínio escolhido?

### 2. Implementar arquiteturas de coordenação multiagente com LangGraph

- [ ] O aluno implementou uma arquitetura supervisor com subgraphs no LangGraph, compondo pelo menos um agente especializado adicional?
- [ ] O aluno implementou pelo menos um dos cinco padrões de workflow multiagente (rede, reflexão, sequencial, hierárquico ou híbrido) com `StateGraph`?
- [ ] O aluno comparou o LangGraph com outro orquestrador multiagente e justificou a escolha para o próprio sistema?
- [ ] O aluno estruturou um protocolo de cooperação com memória compartilhada entre os agentes do sistema?
- [ ] O aluno implementou um mecanismo de verificação cruzada entre agentes ou avaliou um cenário de roteamento supervisionado de ponta a ponta no próprio domínio, com evidência de que a coordenação mudou o resultado?

### 3. Avaliar protocolos de interoperabilidade, confiabilidade e governança ética em sistemas multiagente

- [ ] O aluno estruturou a comunicação entre agentes seguindo as convenções do protocolo A2A?
- [ ] O aluno avaliou se um protocolo de transação econômica como o ACP se aplicaria ao próprio sistema, justificando a conclusão por escrito?
- [ ] O aluno produziu saída estruturada e, quando pertinente, em streaming ao longo do fluxo multiagente?
- [ ] O aluno projetou pelo menos um ponto de checkpoint humano com as modalidades interrupt, authorize e resume, exercitado em uma execução real?
- [ ] O aluno definiu uma estratégia explícita para double-texting ou multitarefa no próprio sistema?
- [ ] O aluno aplicou guardrails éticos e de segurança e avaliou, com evidência específica do próprio sistema, riscos de autonomia, decepção e responsabilização?

### 4. Configurar a infraestrutura de produção e o ciclo de testes de sistemas multiagente

- [ ] O aluno configurou o deployment do sistema com LangServe ou LangGraph Platform?
- [ ] O aluno instrumentou o sistema com observabilidade via LangSmith?
- [ ] O aluno estruturou um vector store de produção com Supabase e PGVector, quando o domínio exigiu recuperação de conhecimento?
- [ ] O aluno construiu um dataset e avaliadores adequados a um sistema multiagente?
- [ ] O aluno avaliou a performance do sistema em mais de uma granularidade (resposta, passo e trajetória)?
- [ ] O aluno monitorou o sistema em produção com tracing e diagnosticou e corrigiu pelo menos um erro real?

### 5. Aplicar padrões arquiteturais na composição de sistemas multiagentes

- [ ] O aluno nomeou explicitamente, para cada mecanismo de coordenação do sistema, o padrão arquitetural correspondente (Agent Router, Supervisor, Swarm, Blackboard, Contract-Net ou Consenso)?
- [ ] O aluno reconstruiu pelo menos uma parte do sistema para que ela correspondesse de fato ao padrão nomeado?
- [ ] O aluno introduziu um mecanismo de consenso ponderado em pelo menos um ponto de divergência real entre agentes?
- [ ] O aluno implementou um agente auditor com o padrão Instruction Fidelity Auditing ou um padrão de resiliência como Watchdog Timeout e retry adaptativo?
- [ ] O aluno diagnosticou as limitações arquiteturais da versão anterior do sistema e a redesenhou como um sistema hierárquico com `AgentTool`?
- [ ] O aluno elaborou a arquitetura pattern-first resultante comparando pelo menos um componente em dois frameworks diferentes, justificando a escolha por escrito?
