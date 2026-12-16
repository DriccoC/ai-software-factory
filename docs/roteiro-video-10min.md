# Roteiro do vídeo — versão de 10 minutos

Entregável 4 do enunciado. A versão longa, bloco a bloco, está em [roteiro-video-40min.md](roteiro-video-40min.md).

## Objetivo

Em 10 minutos, o vídeo mostra a fábrica **rodando**, com os agentes conversando entre si e uma explicação curta de
cada troca, e fecha com os resultados medidos. Ele responde a quatro perguntas:

1. **Quantos agentes existem, o que cada um faz e quem é o supervisor** (cena 2).
2. **Como eles conversam:** delegação do supervisor, troca A2A, quadro compartilhado, execução em paralelo, consenso e
   pontos de decisão humana (cenas 3 a 5).
3. **Quais técnicas do curso estão em cada parte**, dos cinco blocos da rubrica (todas as cenas; o mapa completo está em
   [Técnicas do curso no vídeo](#técnicas-do-curso-no-vídeo)).
4. **O que os números mostraram** (cenas 6 a 8).

O enunciado exige, no vídeo, coordenação **real** entre agentes, não roteirizada nem narrada em texto:

- um supervisor ou router delegando a um especialista e o resultado **composto de volta** (cenas 3 e 4);
- pelo menos um mecanismo de produção ou confiabilidade em ação. Aparecem quatro: os checkpoints humanos H1 e H2, os
  guardrails (portões objetivos, veto, recusa por double-texting) e o Auditor sinalizando (cenas 4 e 5).

Por isso, as cenas 3, 4 e 5 usam uma execução **real** com o Qwen 2.5 14B local, não o modo demonstração.

## Linha do tempo

| Tempo | Cena | O que aparece | Blocos da rubrica |
|---|---|---|---|
| 0:00–0:30 | 1. Abertura | webcam | — |
| 0:30–2:10 | 2. Os 13 agentes e o supervisor | figura 1 do relatório e tabela 1.3 | 1, 2 e 3 |
| 2:10–2:45 | 3. Agent Router e triagem, ao vivo | Streamlit | 2, 4 e 5 |
| 2:45–4:35 | 4. Planejamento: delegação, quadro e H1, ao vivo | Streamlit, com cortes | 2 e 3 |
| 4:35–6:15 | 5. Engenharia: paralelo, consenso, Auditor e H2, ao vivo | Streamlit, com cortes | 2, 3 e 5 |
| 6:15–7:05 | 6. Produção: Agent Server, LangSmith e o erro real | LangSmith | 4 |
| 7:05–8:15 | 7. Pattern-first: auditoria, reconstrução, watchdog, hierarquia e CrewAI | relatório, figura 2 | 5 |
| 8:15–9:20 | 8. Resultados e o achado do juiz | relatório, seção 3 | 4 |
| 9:20–10:00 | 9. Limitações, ACP e uso de IA | webcam | 3 e uso de IA |

As falas abaixo somam cerca de 1.230 palavras: perto de 9 minutos num ritmo de 140 palavras por minuto, e o resto são
pausas de tela (nas cenas 4 e 5, a tela trabalha enquanto você fala). Ensaie cada cena com cronômetro. São sugestões; fale com as suas palavras, mas mantenha os números. **Cole** as mensagens no chat em vez de
digitar, para não gastar tempo.

## Preparação

**Grave em partes e monte.** Com o Qwen local, o planejamento leva cerca de 10 minutos e a demanda completa perto de
uma hora. Grave a execução inteira antes, use só os trechos das cenas 4 e 5 e diga no vídeo que houve cortes ("cortei
a espera do modelo local").

**Ambiente** (na pasta do projeto; o `.env` com `LANGSMITH_TRACING=true` manda os traces para o projeto
`ai-software-factory`):

1. Abra o **Docker Desktop**. O QA roda os testes num container sem rede, e o Supabase também roda no Docker.
2. Suba o Supabase local (o `.env` usa `RAG_BACKEND=supabase`):
   ```bash
   supabase start -x gotrue,realtime,storage-api,imgproxy,mailpit,edge-runtime,logflare,vector,supavisor
   ```
3. Aqueça o modelo:
   ```bash
   ollama run qwen2.5:14b ""
   ```
4. Use uma cópia do backlog, para a entrega autorizada não sujar o backlog-semente:
   ```bash
   cp dados/backlog.db /tmp/backlog-video.db
   ```
5. Confira que o `.env` tem `GITHUB_ESCRITA_REAL=0`: o PR fica simulado, publicado só no espelho local.
6. Suba o Agent Server dos especialistas, num terminal próprio:
   ```bash
   cd servidores/especialistas && LLM_PROVIDER=ollama FABRICA_BACKLOG=/tmp/backlog-video.db FABRICA_FERRAMENTAS=mcp ../../.venv/bin/langgraph dev --no-browser --port 2024
   ```
7. Publique os Agent Cards:
   ```bash
   .venv/bin/python scripts/registrar_agentes.py
   ```
8. Abra a interface:
   ```bash
   LLM_PROVIDER=ollama FABRICA_BACKLOG=/tmp/backlog-video.db FABRICA_FERRAMENTAS=mcp .venv/bin/streamlit run app.py
   ```
   Na página **Fabrica multiagente**, escolha o transporte **A2A (Agent Server)** e a arquitetura **Versão 1**.

**Abas abertas:**

- Streamlit;
- o [relatório em PDF](../relatorio/adriano_carvalho_ai-agents_langgraph-multiagent.pdf), na figura 1 (seção 1.4), na
  tabela dos agentes (seção 1.3), na figura 2 e nas tabelas das seções 3.2 e 3.3;
- o LangSmith: o projeto `ai-software-factory` (para o trace da demanda gravada) e os traces de antes e depois do
  erro 1, com os links em [registro-langsmith.md](registro-langsmith.md) (seção do erro real).

**Partes a gravar:**

| Parte | Conteúdo | Cenas |
|---|---|---|
| A | webcam: abertura e fechamento | 1 e 9 |
| B | demanda duplicada (cerca de 20 s, sem corte) | 3 |
| C | demanda nova do PagaFacil, do envio até a Entrega (cerca de 1 hora, para cortar) | 4 e 5 |
| D | navegação no LangSmith | 6 |
| E | relatório e figuras, com a sua voz por cima | 2, 7 e 8 |

**Gravação:** Loom ou OBS, com tela e webcam (enquadrada, com boa luz e sem ruído). Depois: assista ao vídeo para
conferir áudio e imagem, suba no Google Drive da conta Infnet e compartilhe como "qualquer pessoa com o link".

## Cenas

### 1. Abertura — 0:00–0:30 (webcam em destaque)

> "Olá, sou o Adriano. Este é o AI Software Factory, o projeto de Arquiteturas Multiagentes com LangGraph. O Tech Lead
> que construí na disciplina anterior virou o supervisor de uma fábrica de software com treze agentes. Uma demanda em
> português vira plano, código revisado e testado e pull request, com uma pessoa aprovando tudo que tem efeito. Vou
> mostrar a fábrica rodando e o que medi."

### 2. Os 13 agentes e o supervisor — 0:30–2:10 (relatório: figura 1 e tabela da seção 1.3)

**Tela:** comece na figura 1 (o fluxo da versão 1) e passe para a tabela dos agentes enquanto fala de cada um.

> "São treze agentes. O supervisor é o **Tech Lead**: ele recebe a demanda, faz a triagem, delega aos especialistas,
> compõe o resultado e conduz as aprovações humanas.
>
> Os dez especialistas são os papéis de um time de software. No planejamento, o **Requisitos** escreve as histórias
> com critérios em Gherkin, o **Arquiteto** escreve o ADR e confere vulnerabilidades, e o **Estimador** calcula a
> capacidade da sprint. Na engenharia, o **Gerador** escreve o código numa branch, e três agentes verificam em
> paralelo: o **Revisor**, o **QA**, que roda os testes num container sem rede, e a **Segurança**, que pode vetar.
> Depois vêm a **Documentação**, o **Auditor**, que confere se as instruções foram cumpridas, e a **Entrega**, que
> abre o PR. Ela é determinística e é o único agente com efeito externo. Os dois últimos são os **líderes de célula**
> da versão hierárquica, que mostro no fim.
>
> Cada agente é um StateGraph próprio, com o laço ReAct de ToolNode e tools_condition e um checkpointer por thread.
> No Tech Lead, o histórico ainda é filtrado, aparado e mesclado antes de cada chamada. Comparei o ReAct com
> Plan-and-Execute: acertaram igual, mas o Plan-and-Execute levou 4,4 vezes o tempo, então o planejamento explícito
> subiu para o supervisor. Cada agente é publicado como assistant no Agent Server do LangGraph, com Agent Card, e eles
> conversam pelo protocolo A2A, compartilhando um quadro, o padrão Blackboard, em que cada seção tem um único dono."

### 3. Agent Router e triagem, ao vivo — 2:10–2:45 (Streamlit, parte B)

**Mensagem:** "No Portal, quero que o cliente possa pagar a fatura por Pix."

**Na tela:** a linha 🧭 **Agent Router** com a classificação e a justificativa, depois a linha 🔎 **Triagem** dizendo
que a demanda é duplicada, com a história 133. Nenhum especialista é chamado.

> "Primeiro, uma demanda que já existe. O Agent Router da entrada classifica a mensagem em ação e recurso, aqui
> implementar uma funcionalidade, e consulta um grafo de capacidades montado a partir dos Agent Cards. A triagem do
> Tech Lead busca no backlog, acha a história 133 e para, sem acordar nenhum especialista. Isso já foi um erro real:
> a busca não achava a duplicata, e a fábrica replanejava tudo por meia hora. Achei pelo trace; mostro daqui a pouco."

### 4. Planejamento: delegação, quadro e H1, ao vivo — 2:45–4:35 (Streamlit, parte C, com cortes)

Clique em **Nova conversa**. **Mensagem:** "No PagaFacil, quero registrar a data de vencimento na cobrança e recusar o
pagamento depois do vencimento."

**Na tela, na ordem em que aparece:**

1. 🧑‍💼 **Tech Lead** escolhendo o Requisitos, com a justificativa (quem está elegível e quem espera).
2. As linhas com **↳**: os passos internos do Requisitos (consultas ao manual), transmitidos em streaming.
3. A volta ao Tech Lead, que escolhe o Arquiteto e registra que o **Estimador espera** a arquitetura.
4. Depois do corte, o Estimador termina e aparece o **H1** com as histórias, o ADR e a estimativa.
5. Abra **🗂️ Quadro (Blackboard)** e mostre a linha **Escritas** (`requisitos→especificacao`,
   `arquiteto→arquitetura`, `estimador→estimativa`).
6. No H1, escolha **editar**, escreva a observação e clique em **Enviar decisão**.

> "Agora uma demanda nova. Cada linha é um agente falando. O Tech Lead decide o próximo passo e manda a tarefa ao
> Requisitos por A2A: uma chamada message/stream para outro servidor, com a tarefa num DataPart. As linhas com a
> setinha são os passos internos do especialista, que chegam em streaming: ele consulta o manual de engenharia,
> guardado no Supabase com PGVector, por um servidor MCP.
>
> A especificação volta e entra no quadro, assinada pelo Requisitos. Quem escolhe o próximo agente é o controlador do
> Blackboard, sem LLM: o Arquiteto fica elegível, e o Estimador espera, porque lê a arquitetura que ainda vai ser
> escrita. A ordem sai dos dados, não de um prompt.
>
> [corte] Cortei a espera do modelo local. O Estimador terminou, e o Tech Lead compôs o plano: histórias, ADR e
> estimativa, cada parte de um agente. No quadro dá para ver quem escreveu cada seção.
>
> Este é o primeiro checkpoint humano, o H1. O grafo parou com interrupt, e o estado está no checkpointer. Vou
> editar: 'a recusa deve devolver HTTP 422 com a data de vencimento'. Envio, e o grafo retoma do mesmo ponto, com a
> minha observação valendo mais que a especificação."

### 5. Engenharia: paralelo, consenso, Auditor e H2, ao vivo — 4:35–6:15 (Streamlit, parte C, com cortes)

**Na tela:** ⌨️ **Gerador de Código**; a linha 🧑‍💼 **Tech Lead** "fan-out: Revisor, QA e Segurança em paralelo"; os
três pareceres; ⚖️ **Consenso** com a decisão e o placar; se der "ajustar", o Gerador de novo; 📝 **Documentação**;
🧾 **Avaliador / Auditor**; e o **H2**, com a auditoria de fidelidade e as instruções cumpridas ou não.

> "[corte] Com o plano aprovado, o Tech Lead delega ao Gerador, que escreve o código numa branch do repositório
> sandbox. Em seguida vem um fan-out: Revisor, QA e Segurança recebem o mesmo commit e trabalham em paralelo, no mesmo
> passo do grafo, cada um devolvendo um voto com confiança em saída estruturada.
>
> Aqui eles divergem de verdade, por isso há consenso ponderado. Primeiro os portões objetivos, que não se votam: erro
> de lint, teste falhando e veto da Segurança. Depois a votação: o QA pesa 0,40, porque é o único que executa os
> testes; o Revisor, 0,35; a Segurança, 0,25.
>
> [se der 'ajustar'] Deu ajustar, e os achados voltam ao Gerador: é o laço de reflexão, a verificação cruzada mudando
> o resultado.
>
> [corte] A Documentação escreve o README e o texto do PR, e o Auditor confere a fidelidade: cada instrução original,
> inclusive a minha observação do H1, contra o que está no git. Este é o segundo checkpoint, o H2, de autorização."

Fale **um** dos dois finais, conforme o resultado da gravação:

> **Auditoria não fiel (provável com o Qwen):** "O Auditor sinalizou um problema. Para autorizar assim eu teria de
> justificar. Vou rejeitar, com o motivo."
>
> **Auditoria fiel:** "Autorizo, e só agora a Entrega publica: nenhum efeito externo acontece sem o H2."

**Opcional (10 s), um guardrail ao vivo:** com o H2 pendente, cole qualquer mensagem no chat. A fábrica recusa, porque
há uma decisão pendente. Fale: "Mensagem nova com decisão pendente é recusada. É a estratégia de double-texting:
mensagens simultâneas entram na fila, e 'cancelar' encerra a pendência."

### 6. Produção: Agent Server, LangSmith e o erro real — 6:15–7:05 (LangSmith, parte D)

**Tela:** o trace da demanda da cena 4 (raiz `tech_lead`, especialistas aninhados com as tags `agente:` e `skill:`);
depois o trace de **antes** do erro 1 e o de **depois**.

> "Por baixo, a fábrica roda em três Agent Servers do LangGraph, para especialistas, supervisor e coordenadores, com
> assistants, threads e runs. Tudo é rastreado no LangSmith. Este é o trace da demanda de agora: a raiz é o Tech Lead,
> e cada especialista aparece aninhado, com as tags de agente e de skill.
>
> E este é o erro real do começo. Antes, a triagem fez três buscas com o termo inteiro, todas vazias, e a demanda
> gastou 1.842 segundos planejando algo que já existia. Depois da correção, uma busca por radical acha a história 133,
> e a demanda encerra em 23 segundos. Foram oito erros reais na fase de produção, todos corrigidos com teste."

### 7. Pattern-first — 7:05–8:15 (relatório: seção 2.5 e figura 2)

**Tela:** a tabela de auditoria e a figura 2 (versão hierárquica). Se tiver gravado, mostre 10 s da versão 2 rodando
(arquitetura **Versão 2** na interface), com as linhas 🗂️ **Líder de Planejamento** e 🛠️ **Líder de Engenharia**.

> "No último bloco, confrontei os dezessete mecanismos de coordenação com o livro de padrões. O Agent Router do meio
> do fluxo não correspondia ao nome: era um LLM repetindo a ordem do processo em 69 de 69 decisões. Reconstruí nas
> duas pontas: na entrada, um Agent Router de verdade, que acertou 52 de 52 mensagens; no meio, o controlador do
> Blackboard, sem LLM, que derrubou a parte do Tech Lead de 8,2 mil para 2,5 mil tokens por demanda. Um watchdog, com
> timeout e retry adaptativo, recuperou as duas demandas que teriam caído.
>
> A versão 1 sobrecarregava o supervisor de responsabilidades. Na versão 2, hierárquica, o Tech Lead chama cinco
> subordinados por AgentTool, em vez de dez, e os líderes de Planejamento e de Engenharia resolvem o trabalho da
> célula. Também implementei a célula de qualidade em CrewAI: acertou os mesmos vereditos gastando metade. Fiquei no
> LangGraph pelos checkpoints humanos entre servidores e pela autoria no quadro."

### 8. Resultados e o achado do juiz — 8:15–9:20 (relatório: seções 3.2 e 3.3)

**Tela:** a tabela das três granularidades; depois a de agente único × multiagente.

> "Os resultados. O dataset no LangSmith tem 21 casos, com doze avaliadores em três granularidades: resposta final,
> passo e trajetória. A trajetória foi a mais reveladora: três demandas desviavam na transição entre agentes, mesmo
> com cada agente funcionando bem. Depois do redesenho, a trajetória esperada foi de 0,81 para 0,95, a capacidade
> exata chegou a 1,00, e nenhuma demanda caiu.
>
> Contra um agente único com as mesmas ferramentas, o multiagente teve aderência de 0,90 contra 0,67 e 15 de 15 planos
> contra 12, custando 2,9 vezes os tokens.
>
> E um achado da última fase: o juiz automático, um LLM-as-judge, escrevia a nota como 10 ou 100 contra a própria
> justificativa, e o código cortava em 1. Agora a nota é calculada a partir das listas do próprio juiz, e isso mudou a
> conclusão da comparação."

### 9. Limitações, ACP e uso de IA — 9:20–10:00 (webcam em destaque)

> "Para fechar, as limitações: um modelo local de 14 bilhões de parâmetros para tudo, o juiz igual ao sistema e uma
> amostra de 21 casos. Avaliei também o protocolo ACP: hoje não se aplica, porque nenhum agente compra nada; passaria
> a valer se a fábrica contratasse serviços pagos. O projeto foi desenvolvido com o Claude Code, conforme a política
> Sinal Verde, e verificado por testes, execuções reais e conferência dos números. Obrigado."

Se a calibração do juiz contra as notas humanas estiver pronta antes da gravação, troque "o juiz igual ao sistema" pelo
resultado dela.

## Técnicas do curso no vídeo

Os 29 itens da rubrica e onde cada um aparece. O que não cabe em 10 minutos está no relatório e nos notebooks.

| Bloco | Item da rubrica | Cena | Como aparece |
|---|---|---|---|
| 1 | `StateGraph` com nós e arestas | 2 | fala; cada agente é um grafo próprio |
| 1 | Checkpointer e threads | 2 e 4 | fala; o H1 retoma do checkpoint |
| 1 | Trimming, filtering e merging | 2 | fala, no Tech Lead (números no relatório, seção 2.1, e no notebook 06) |
| 1 | Classificação LLM Call, Chain e Router | — | relatório, seção 2.1, e notebook 06 |
| 1 | ReAct com `ToolNode` e `tools_condition` | 2 e 4 | fala; os passos ↳ de cada especialista são o laço ReAct |
| 1 | Plan-and-Execute comparado ao ReAct | 2 | fala: 4,4 vezes o tempo, mesma corretude |
| 2 | Supervisor com subgraphs | 2, 4 e 5 | o Tech Lead delegando e compondo |
| 2 | Padrão de workflow (híbrido) | 4 e 5 | sequencial no planejamento, paralelo e reflexão na engenharia |
| 2 | Comparação com outro orquestrador | 7 | CrewAI (e a tabela com AutoGen e OpenAI Agents SDK no notebook 07) |
| 2 | Protocolo de cooperação com memória compartilhada | 2 e 4 | o quadro, com a linha de escritas por autor |
| 2 | Verificação cruzada que muda o resultado | 5 | consenso que pede ajuste e laço de reflexão |
| 3 | Convenções A2A | 2 e 4 | Agent Card, `message/stream` com DataPart e eventos SSE, servidores separados |
| 3 | Avaliação do ACP | 9 | fala |
| 3 | Saída estruturada e streaming | 4 e 5 | linhas transmitidas ao vivo; votos e plano estruturados |
| 3 | Checkpoint humano (interrupt, authorize, resume) | 4 e 5 | H1 editado e retomado; H2 autorizando ou rejeitando |
| 3 | Double-texting | 5 | recusa ao vivo (opcional) e fala |
| 3 | Guardrails e riscos | 5 e 9 | portões objetivos, veto, nada externo sem H2; limitações |
| 4 | Deployment no LangGraph Platform | 6 | três Agent Servers, assistants, threads e runs |
| 4 | LangSmith | 6 | trace com agentes aninhados e tags |
| 4 | Supabase com PGVector | 4 | o Requisitos consultando o manual |
| 4 | Dataset e avaliadores multiagente | 8 | 21 casos e 12 avaliadores |
| 4 | Três granularidades | 8 | tabela da seção 3.2 |
| 4 | Erro real corrigido com tracing | 3 e 6 | duplicata ao vivo; traces de antes e depois |
| 5 | Padrão nomeado por mecanismo | 7 | auditoria dos 17 mecanismos |
| 5 | Parte reconstruída | 3, 4 e 7 | Agent Router de entrada e controlador do Blackboard |
| 5 | Consenso ponderado | 5 | portões e pesos 0,40, 0,35 e 0,25 |
| 5 | Auditor ou Watchdog | 5 e 7 | Auditor ao vivo no H2; watchdog com as 2 recuperações |
| 5 | Redesenho hierárquico com `AgentTool` | 7 | figura 2 e, se gravada, a versão 2 rodando |
| 5 | Comparação de frameworks | 7 | LangGraph × CrewAI e a justificativa |

## Checklist do enunciado

| Exigência | Cena |
|---|---|
| Tela e webcam | todas; webcam em destaque nas cenas 1 e 9 |
| Coordenação real, não roteirizada | 3, 4 e 5, com o Qwen local |
| Supervisor ou router delegando a um especialista | 3 (Agent Router) e 4 (Tech Lead → Requisitos) |
| Resultado composto de volta | 4 (plano no H1 e quadro com os autores) |
| Mecanismo de produção ou confiabilidade em ação | 4 (H1), 5 (H2, consenso, Auditor, recusa por double-texting) |
| Quantos agentes, o que fazem e quem supervisiona | 2 |
| Decisões justificadas | 2, 5, 7 e 8 |
| Duração | 10:00 |
