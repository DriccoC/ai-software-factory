# Roteiro do vídeo — versão de 10 minutos

Entregável 4 do enunciado. A versão longa, bloco a bloco, está em [roteiro-video-40min.md](roteiro-video-40min.md).

## O que o professor precisa ver

O enunciado pede, no vídeo, **coordenação real entre agentes** (não roteirizada nem narrada em texto):

1. um supervisor ou router delegando a um agente especializado e o resultado **composto de volta**;
2. pelo menos um mecanismo de produção ou confiabilidade em ação: checkpoint humano, guardrail, watchdog ou auditor.

Além disso, a avaliação considera "a qualidade da análise, a coerência das decisões técnicas e a capacidade de
justificar escolhas". Em 10 minutos, o vídeo mostra os dois itens obrigatórios **ao vivo** e usa o resto do tempo para
o que diferencia o trabalho: decisões justificadas com medição, erros reais achados e corrigidos e o redesenho
pattern-first.

| Tempo | Cena | Item da rubrica |
|---|---|---|
| 0:00–0:40 | 1. Abertura | — |
| 0:40–1:40 | 2. Arquitetura e por que multiagente | blocos 1 e 2 (decomposição, supervisor, orquestrador) |
| 1:40–2:20 | 3. Agent Router e triagem ao vivo | bloco 5 (Agent Router), bloco 4 (erro real) |
| 2:20–4:40 | 4. Delegação, composição e H1 ao vivo | **delegação e composição**; **checkpoint humano**; Blackboard |
| 4:40–6:10 | 5. Qualidade em paralelo, consenso, Auditor e H2 | **auditor**; **guardrails**; consenso ponderado; workflow híbrido |
| 6:10–7:10 | 6. LangSmith: rastreio e erro real | bloco 4 (LangSmith, avaliação, erro real) |
| 7:10–8:30 | 7. Pattern-first em números | bloco 5 (auditoria, reconstrução, watchdog, AgentTool, CrewAI) |
| 8:30–9:20 | 8. Resultado honesto e o achado do juiz | bloco 4 (granularidades, comparação) |
| 9:20–10:00 | 9. Fechamento | uso de IA |

## Preparação

**Grave em partes e monte.** Com o Qwen local, uma demanda completa leva perto de uma hora (o planejamento, cerca de
10 min). Grave a execução inteira antes e use só os trechos das cenas 4 e 5, dizendo no vídeo que houve cortes ("cortei
a espera do modelo local"). Com crédito na API, o Claude faz a mesma demanda 4 a 5 vezes mais rápido.

**Ambiente** (na pasta do projeto; o `.env` com `LANGSMITH_TRACING=true` manda os traces para o projeto
`ai-software-factory`):

1. Ollama aquecido (`ollama run qwen2.5:14b ""`). Se o `.env` tiver `RAG_BACKEND=supabase`, suba o Supabase local
   (`supabase start`).
2. Backlog de cópia, para a entrega autorizada não sujar o backlog-semente:
   ```bash
   cp dados/backlog.db /tmp/backlog-video.db
   ```
3. Agent Server dos especialistas:
   ```bash
   cd servidores/especialistas && LLM_PROVIDER=ollama FABRICA_BACKLOG=/tmp/backlog-video.db FABRICA_FERRAMENTAS=mcp ../../.venv/bin/langgraph dev --no-browser --port 2024
   ```
4. Agent Cards publicados:
   ```bash
   .venv/bin/python scripts/registrar_agentes.py
   ```
5. Interface:
   ```bash
   LLM_PROVIDER=ollama FABRICA_BACKLOG=/tmp/backlog-video.db FABRICA_FERRAMENTAS=mcp .venv/bin/streamlit run app.py
   ```
   Na página **Fabrica multiagente**: transporte **A2A (Agent Server)** e arquitetura **versão 1**.

**Abas abertas:** Streamlit, o README no GitHub (diagrama), o LangSmith (projeto `ai-software-factory`, o trace do erro
1 e um experimento) e o [relatório em PDF](../relatorio/adriano_carvalho_ai-agents_langgraph-multiagent.pdf) (tabelas
das seções 3.3 e 3.5).

**Gravação:** Loom ou OBS, com tela e webcam (enquadrada, boa luz, sem ruído). Depois: revisar áudio e vídeo, subir no
Google Drive da conta Infnet e compartilhar como "qualquer pessoa com o link".

## Cenas

### 1. Abertura — 0:00–0:40 (webcam em destaque)

- "Sou o Adriano. Este é o AI Software Factory: o Tech Lead que eu construí na disciplina anterior virou o supervisor de
  uma fábrica de software com 13 agentes, em LangGraph."
- "Uma demanda em português vira plano, código revisado e testado e pull request, com uma pessoa aprovando o que tem
  efeito. Vou mostrar isso rodando, com o modelo local Qwen, e o que medi."

### 2. Arquitetura e por que multiagente — 0:40–1:40 (README)

- O diagrama: Agent Router → triagem → Requisitos, Arquiteto, Estimador → **H1** → Gerador → Revisor, QA e Segurança
  em paralelo → consenso → Documentação → Auditor → **H2** → Entrega.
- **Por que vários agentes:** verificação independente. "Quem escreve o código não é quem diz se os testes passam, e
  quem declara os arquivos alterados não é quem confere o git."
- **Decisões, em uma frase cada:** cada agente é um assistant no Agent Server com Agent Card e A2A; o estado
  compartilhado é um quadro com um dono por seção; fiquei no LangGraph por estado explícito, `interrupt` em qualquer
  nó e A2A nativo, e comparei com o CrewAI na fase 7.

### 3. Agent Router e triagem ao vivo — 1:40–2:20 (Streamlit)

Mensagem: **"No Portal, quero que o cliente possa pagar a fatura por Pix."**

- O Agent Router classifica (implementar, funcionalidade) pelo grafo de capacidades; a triagem acha a **história 133** e
  para, citando o chamado (cerca de 20 s).
- "Isto era um erro real de produção: a busca não achava a duplicata e a fábrica planejava tudo de novo por meia hora.
  Achei pelo trace, já mostro."

### 4. Delegação, composição e H1 ao vivo — 2:20–4:40 (Streamlit, com cortes)

**Nova conversa.** Mensagem: **"No PagaFacil, quero registrar a data de vencimento na cobrança e recusar o pagamento
depois do vencimento."**

- **Delegação, enquanto acontece:** o roteador escolhe o Requisitos; as linhas ↳ mostram o Requisitos consultando o
  manual; volta ao supervisor; o roteador escolhe o Arquiteto e **registra que o Estimador espera a arquitetura**
  ("é o controlador do Blackboard: a ordem sai dos dados, não de um LLM").
- **Composição de volta:** o H1 mostra o plano montado com os três artefatos (histórias, ADR, estimativa). Abra o
  **🗂️ Quadro** e mostre os autores ("requisitos → especificação", "arquiteto → arquitetura").
- **Checkpoint humano:** escolha **editar** e escreva "a recusa deve devolver HTTP 422 com a data de vencimento".
  "O grafo pausou com `interrupt`, o estado está no checkpoint, e retoma daqui."

### 5. Qualidade em paralelo, consenso, Auditor e H2 — 4:40–6:10 (Streamlit, com cortes)

- **Fan-out:** "Revisor, QA e Segurança em paralelo, sobre o mesmo commit." Mostre cada voto com a confiança.
- **⚖️ Consenso:** "Primeiro os portões objetivos, que não se votam: lint, teste falhando, veto da Segurança. Depois a
  votação ponderada, com o QA pesando mais porque ele executa os testes." Se der "ajustar", mostre o Gerador recebendo
  os achados (laço de reflexão).
- **Auditor e H2:** a tela de autorização mostra a auditoria de fidelidade, inclusive a observação dada no H1.
  - Se a auditoria for **não fiel** (provável com o Qwen): "o auditor sinalizou; autorizar exige justificativa". Rejeite
    com o motivo.
  - Se for **fiel**: autorize; a Entrega publica no espelho local e registra no backlog de cópia.

### 6. LangSmith: rastreio e erro real — 6:10–7:10 (navegador)

- O trace da demanda da cena 4: raiz `tech_lead`, especialistas aninhados com as tags `agente:` e `skill:`.
- **Erro real 1, antes e depois:** antes, a triagem fez três buscas com o termo inteiro e todas voltaram vazias, e a
  demanda gastou 1.842 s planejando; depois, uma busca por radical acha a história 133 e encerra.
- "São 8 erros reais da fase 6, todos corrigidos com teste de regressão."

### 7. Pattern-first em números — 7:10–8:30 (relatório, seções 2.5 e 3.5)

Fale sobre os números, um por frase:

- **Auditoria:** 17 mecanismos confrontados com o livro; o "Agent Router" do meio do fluxo **não correspondia**. Era
  um LLM repetindo a ordem do processo em 69 de 69 decisões.
- **Reconstrução:** Agent Router com grafo de capacidades (52 de 52 mensagens no caminho certo, contra 48) e
  controlador do Blackboard sem LLM (o Tech Lead caiu de 8,2 mil para 2,5 mil tokens por demanda).
- **Watchdog:** recuperou as 2 demandas que teriam caído, uma por repetição do modelo e outra por estouro de prazo.
- **Hierarquia com `AgentTool`:** Tech Lead de 10 para 5 subordinados e de 24 para 16 nós; o laço de qualidade foi
  para a célula de Engenharia.
- **CrewAI:** a mesma célula de qualidade; acertou os mesmos vereditos gastando metade. "Fiquei no LangGraph pelos
  pontos humanos entre servidores e pela autoria no quadro, e copiei do CrewAI a proteção contra chamada repetida. O QA
  tinha rodado a mesma suíte 18 vezes."

### 8. Resultado honesto e o achado do juiz — 8:30–9:20 (relatório, seção 3.3)

- "No planejamento, o multiagente da fase 7 passou o agente único: aderência 0,90 contra 0,67, planos 15 de 15 contra
  12, duplicidade 4 de 5 contra 3. Custa 2,9 vezes os tokens."
- "Esse resultado mudou na última fase. O juiz automático dava nota 1 contra a própria justificativa: o Qwen escrevia
  a nota como 10 ou 100, e o código cortava em 1. Agora o código calcula a nota a partir das listas do próprio juiz. Na
  versão antiga, os dois sistemas pareciam empatados."

### 9. Fechamento — 9:20–10:00 (webcam)

- **Limitações:** um modelo local de 14B para tudo, o juiz igual ao sistema e a calibração humana pendente.
- **Uso de IA:** "desenvolvido com o Claude Code, conforme a política Sinal Verde. A verificação foi por testes,
  execuções reais e conferência dos números, e foi ela que achou boa parte dos erros que mostrei."

## Checklist

| Exigência | Cena |
|---|---|
| Tela e webcam | todas; webcam em destaque nas cenas 1 e 9 |
| Delegação a especialista | 3 e 4 |
| Resultado composto de volta | 4 (H1 e quadro) |
| Checkpoint humano exercitado | 4 (H1, editar) e 5 (H2) |
| Auditor sinalizando | 5 |
| Guardrail | 5 (portões objetivos) |
| Decisões justificadas | 2, 7 e 8 |
