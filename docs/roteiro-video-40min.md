# Roteiro do vídeo — versão de 40 minutos

Versão longa da demonstração, bloco a bloco da rubrica. A versão de 10 minutos, com só o essencial, está em
[roteiro-video-10min.md](roteiro-video-10min.md).

## Objetivo

Mostrar os 29 itens da rubrica funcionando ou medidos, com as decisões justificadas. Os dois itens obrigatórios do
vídeo aparecem ao vivo:

1. **Delegação com composição de volta** (cenas 6 e 7).
2. **Mecanismos de confiabilidade em ação:** H1 e H2, Auditor, guardrails, orçamento e watchdog (cenas 7, 8, 9 e 12).

A ordem segue os blocos do enunciado. Cada bloco tem uma parte **ao vivo** (Streamlit, notebook ou Agent Server) e uma
parte de **resultado medido** (relatório, LangSmith).

| Tempo | Cena | Bloco |
|---|---|---|
| 0:00–2:00 | 1. Abertura | — |
| 2:00–6:00 | 2. Domínio, decomposição e arquitetura | visão geral |
| 6:00–11:00 | 3. O agente como grafo (notebook 06) | 1 |
| 11:00–13:00 | 4. Orquestrador e protocolo de cooperação | 2 |
| 13:00–15:00 | 5. Agent Router e triagem ao vivo | 2 e 5 |
| 15:00–20:00 | 6. Delegação, composição e H1 ao vivo | 2 e 3 |
| 20:00–24:00 | 7. Metade de código: reflexão, paralelo, consenso, Auditor e H2 | 2, 3 e 5 |
| 24:00–27:00 | 8. A2A ao vivo, double-texting e ACP (notebook 08) | 3 |
| 27:00–29:00 | 9. Guardrails acionados e análise de riscos | 3 |
| 29:00–33:00 | 10. Produção: Agent Server, Supabase, LangSmith e avaliação | 4 |
| 33:00–35:00 | 11. Erro real com tracing | 4 |
| 35:00–38:30 | 12. Pattern-first: auditoria, reconstrução, watchdog, hierarquia e CrewAI | 5 |
| 38:30–40:00 | 13. O achado do juiz, limitações e fechamento | 4 e uso de IA |

## Preparação

A mesma da [versão de 10 minutos](roteiro-video-10min.md#preparação), com estes acréscimos:

- **Agent Server de demonstração**, para a cena 8 (troca A2A sem chave):
  ```bash
  .venv/bin/python scripts/servidor_demonstracao.py --porta 2124
  ```
  Na cena 8, rode a seção 1 do notebook 08 com `FABRICA_A2A_URL=http://127.0.0.1:2124`, ou mostre as saídas gravadas
  do notebook.
- **Notebooks** 06, 08, 09 e 10 abertos no VS Code, já executados (as saídas gravadas valem como evidência; reexecute
  uma célula ou outra ao vivo).
- **Duas execuções gravadas antes**, com o Qwen: a demanda completa das cenas 6 e 7 (cerca de uma hora) e, para a cena
  9, uma demanda com `ORCAMENTO_TOKENS_DEMANDA=3000` (pausa de orçamento em poucos minutos).
- **Versão 2** para a cena 12: reinicie a interface com o seletor **Arquitetura: versão 2**. Para mostrar os três Agent
  Servers, siga a [fase 7, verificação](fase7-redesenho-pattern-first.md#verificação).

## Cenas

### 1. Abertura — 0:00–2:00 (webcam)

- Apresentação, a disciplina e a continuidade com o Tech Lead da etapa anterior.
- O problema da NovaForja (fictícia): demandas vagas, capacidade do time, normas do manual, bibliotecas seguras e código
  revisado, com controle humano sobre o que tem efeito.
- O roteiro do vídeo, bloco a bloco.

### 2. Domínio, decomposição e arquitetura — 2:00–6:00 (README e relatório, seção 1)

- Os 13 agentes e o que cada um escreve no quadro (tabela do relatório, seção 1.3).
- **Por que multiagente:** verificação independente (código × testes, declaração × git) e papéis que já existem num
  time. **Onde não compensa sozinho:** o custo (2,8 vezes os tokens no planejamento).
- Versão 1 (supervisor com workflow híbrido) e versão 2 (hierárquica com `AgentTool`): figuras 1 e 2 do relatório.
- Implantação: Agent Servers separados, MCP para ferramentas, Supabase com PGVector, sandbox Docker sem rede, LangSmith.

### 3. O agente como grafo — 6:00–11:00 (notebook 06)

- §1: os nós e as arestas do Tech Lead; `tools_condition` no lugar do laço do `AgentExecutor`.
- §3: **persistência ao vivo:** a pausa no portão numa instância e a aprovação noutra, sobre o mesmo checkpoint.
- §4: filtering, trimming e merging, com mensagens e tokens antes e depois.
- §5: a classificação ("um Router que envolve um laço ReAct").
- §6 e §7: Plan-and-Execute × ReAct com Claude (4,4 vezes o tempo, mesma corretude) e a ordem fixa (−14% de latência).
  **Decisão:** ReAct no Tech Lead; o planejamento explícito subiu para o supervisor.

### 4. Orquestrador e protocolo de cooperação — 11:00–13:00 (notebook 07, §4 e §5)

- A tabela LangGraph × AutoGen/MAF × OpenAI Agents SDK e os motivos da escolha.
- O quadro: um dono por seção, a escrita recusada (`'gerador' não pode escrever em 'pareceres.revisor'`), a fatia que
  cada agente recebe e a memória privada de cada especialista.

### 5. Agent Router e triagem ao vivo — 13:00–15:00 (Streamlit)

Mensagem: **"No Portal, quero que o cliente possa pagar a fatura por Pix."** A triagem acha a história 133 e para. Mostre
também uma consulta ("Qual o saldo de pontos da sprint 13 do Portal?"), que o Agent Router manda para o Tech Lead ReAct.

### 6. Delegação, composição e H1 ao vivo — 15:00–20:00 (Streamlit, execução gravada)

Mensagem: **"No PagaFacil, quero registrar a data de vencimento na cobrança e recusar o pagamento depois do vencimento."**

- Cada decisão do roteador com a justificativa (elegíveis e quem espera); os passos internos de cada especialista.
- O H1 com o plano composto (histórias, ADR, estimativa); o painel do quadro com os autores; as rotas.
- **Editar** no H1 com uma observação; a retomada.

### 7. Metade de código — 20:00–24:00 (Streamlit, execução gravada)

- Gerador → fan-out (Revisor, QA e Segurança no mesmo superstep) → consenso com portões e votos → "ajustar" com os
  achados (reflexão) → nova rodada.
- **Por que o QA pesa mais:** na execução real da fase 3, a revisão sem execução deixou 2 testes falhando.
- Documentação → **Auditor** (instruções originais, incluindo a observação do H1, e conferência do processo contra o
  git) → **H2**. Mostre a regra: autorizar uma auditoria não fiel exige justificativa.
- A resposta final composta e a `EntregaFabrica`.

### 8. A2A ao vivo, double-texting e ACP — 24:00–27:00 (notebook 08)

- §1 com o Agent Server de demonstração: o Agent Card, o `message/send` com `TextPart` e `DataPart`, os eventos SSE,
  `input-required` ("Para qual projeto é esta demanda?") e a retomada da mesma tarefa.
- A execução real com Claude por A2A (supervisor e especialistas em servidores separados).
- §5: mensagem nova com pendência é **recusada**; "cancelar" encerra; mensagens simultâneas são **enfileiradas**. Por
  que não interromper nem reverter.
- §2: por que o ACP não se aplica hoje e quando passaria a se aplicar.

### 9. Guardrails acionados e análise de riscos — 27:00–29:00 (notebook 08, §6, e a execução gravada do orçamento)

- Cada guardrail acionado: ferramenta fora da allowlist, SQL que apaga, escrita fora do workspace ou no `.git`,
  Entrega sem H2.
- O **orçamento** parando a demanda, com o gasto por agente (execução gravada).
- Riscos com casos reais: decepção (saldo sem ferramenta, arquivos declarados que não existiam, versão "segura"
  vulnerável), autonomia (o limite no efeito colateral) e responsabilização (autoria, rotas, custos, matriz RACI).

### 10. Produção e avaliação — 29:00–33:00 (notebook 09 e LangSmith)

- §1: assistants, threads e runs pelo SDK; a imagem do `langgraph build` e por que o caminho é o `langgraph dev`.
- §2: Supabase com PGVector, RLS e a paridade com o FAISS (10 de 10).
- LangSmith: o projeto com os traces por agente, o dataset `fabrica-demandas`, um experimento e a fila de anotação.
- §4 e §5: os 12 avaliadores (por que heurísticos onde há verdade calculável) e a tabela das três granularidades. O que
  cada uma mostrou: o problema estava no **passo** e na **trajetória** (3 demandas desviadas pelo roteamento), não na
  resposta final.

### 11. Erro real com tracing — 33:00–35:00 (LangSmith e notebook 09, §7)

- O trace de antes (três buscas vazias, 1.842 s planejando) e o de depois (uma busca, 23 s, duplicata).
- A reprodução ao vivo no notebook: a consulta antiga devolve vazio, a nova acha a história 133.
- A tabela dos outros sete erros e o achado 9, que virou o watchdog.

### 12. Pattern-first — 35:00–38:30 (notebook 10 e Streamlit na versão 2)

- §1: a auditoria (6 fiéis, 7 parciais, 1 não corresponde, 1 ausente, 2 não se aplicam) e por que Contract-Net e Swarm
  não se aplicam.
- §2: o Agent Router com grafo de capacidades (52 de 52) e o controlador do Blackboard (8,2 mil → 2,5 mil tokens).
- §3: o consenso nos cenários, inclusive os dados reais da fase 5 em porcentagem.
- §4: o watchdog com o transporte falso (mutação do prompt e circuit breaker) e as 2 recuperações reais.
- §5 e §6: o diagnóstico (a sobrecarga era de responsabilidade, não de contexto) e a versão 2. **Ao vivo**, a mesma
  demanda na versão 2: o Tech Lead só vê 5 subordinados e o consenso é da célula de Engenharia.
- §7: LangGraph × CrewAI, as medições, o laço de 18 execuções e a justificativa de ficar no LangGraph.

### 13. O achado do juiz, limitações e fechamento — 38:30–40:00 (relatório e webcam)

- O juiz escrevia a nota como 10 ou 100 contra a própria justificativa; a correção e o rejulgamento. Com o juiz
  corrigido, o multiagente passou o agente único em aderência (0,90 × 0,67), e a conclusão da fase 6 mudou.
- Limitações: modelo local de 14B, juiz igual ao sistema, calibração humana pendente, amostra de 21 casos.
- Uso de IA (Claude Code, Sinal Verde) e como os resultados foram verificados.

## Checklist

| Exigência | Cena |
|---|---|
| Tela e webcam | todas; webcam em destaque nas cenas 1 e 13 |
| Delegação e composição de volta | 5, 6 e 12 (versão 2) |
| Checkpoint humano | 3 (portão do Tech Lead), 6 (H1), 7 (H2) |
| Guardrail acionado | 7 (portões objetivos), 9 |
| Watchdog | 12 |
| Auditor sinalizando | 7 |
| Os 29 itens da rubrica | cenas 3 a 12, na ordem dos blocos |
