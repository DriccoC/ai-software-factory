# Fase 6: Avaliação e produção — resultados

Fase 6 do [planejamento](plano-implementacao.md), bloco 4 do enunciado. Critério de aceite: relatório comparativo com as métricas definidas e um erro real diagnosticado e corrigido.

> **Modelo usado.** Os créditos da API da Anthropic continuam esgotados. Tudo o que é medido aqui usa o **Qwen 2.5 14B local** (Ollama), no sistema multiagente, no agente único e no juiz. O modo demonstração só serviu para verificar o encanamento (testes e roteiros), nunca para gerar número.

| Item | O que foi feito | Evidência |
|---|---|---|
| F6.1 Deployment | Agent Server (`langgraph dev`) com assistants, threads e runs pela API; imagem de produção gerada com `langgraph build` | `scripts/demonstrar_agent_server.py`, `relatorio/etapa2/fase6_agent_server_demo.json`, imagem `ai-software-factory:fase6` |
| F6.2 Supabase + PGVector | Manual migrado do FAISS (mesmos 42 trechos) e código do sandbox indexado (31 trechos) para o RAG do Arquiteto e do Gerador | `supabase/migrations/`, `scripts/indexar_supabase.py`, `relatorio/etapa2/fase6_supabase_paridade.json` |
| F6.3 LangSmith | Tag `agente:<nome>` e metadados por agente nos dois transportes; o `contextId` do A2A vira `thread_id` | `fabrica_agentica/observabilidade/rastreio.py` |
| F6.4 Dataset | `fabrica-demandas`: 21 casos (20 demandas e 1 consulta) com gabarito por resposta, passo e trajetória | `evals/dataset.py`, dataset no LangSmith |
| F6.5 Avaliadores | 12 avaliadores nas três granularidades (heurísticos, LLM-as-judge e `agentevals`), mais uma fila de anotação humana | `evals/avaliadores.py`, `scripts/avaliar_fabrica.py` |
| F6.6 Comparação | Agente único × multiagente, mesma LLM base, mesmo dataset. No planejamento, a qualidade fica praticamente empatada, e o multiagente custa 2,8 vezes os tokens e 3,5 vezes o tempo. **Revisto na fase 8:** com o juiz corrigido, a aderência é 0,87 contra 0,67 | seção [Comparação](#f66-agente-único--multiagente), `scripts/comparar_sistemas.py` |
| F6.7 Calibração | Timeouts por agente com 68 durações medidas (insumo do watchdog da F7.3). Pesos do consenso mantidos: só 3 rodadas medidas | `scripts/calibrar_fabrica.py`, `relatorio/etapa2/fase6_calibracao.json` |
| F6.8 Erro real | Oito erros reais achados no tracing e nos logs da produção e da avaliação, todos corrigidos e com teste de regressão; cada um com o trace de antes e a medida de depois | seção [Erros reais](#f68-erros-reais-em-produção) |

## F6.1 Deployment

O caminho principal de produção é o **Agent Server do LangGraph** (`langgraph dev`, com persistência em disco), na topologia da fase 2:

- `:2025`: Agent Server do supervisor (assistant `tech_lead`), que delega por A2A;
- `:2024`: Agent Server dos 10 especialistas, cada um com assistant, Agent Card e endpoint `/a2a/<id>` próprios.

`scripts/demonstrar_agent_server.py` percorre uma demanda inteira **só pela API do Agent Server**, com o SDK oficial (`langgraph_sdk`):

1. **assistants:** lista os 11, com versão, Agent Card e as tags de tracing gravadas na configuração de cada um;
2. **threads:** cria a conversa com metadados de quem pede;
3. **runs:** a demanda em streaming (`updates` e `custom`) até a pausa H1. Depois vêm dois runs com `Command(resume)`: H1 aprova e H2 autoriza;
4. **estado:** lê a `EntregaFabrica` final, o histórico de runs da thread e as threads privadas dos especialistas no outro servidor (o `contextId` do A2A é o `thread_id` lá).

Execução verificada (modo demonstração): 3 runs na mesma thread (0,8 s, 8,0 s e 0,3 s), status `entregue` com PR simulado, e 10 threads privadas no servidor dos especialistas, uma por agente acionado.

**Imagem de produção.** `langgraph build -t ai-software-factory:fase6` gera a imagem do Agent Server com os 11 grafos (2,63 GB). Três ajustes foram necessários:

- **`pyproject.toml` com só as dependências de execução.** O `requirements.txt` continua sendo o do ambiente de desenvolvimento. A imagem base fixa `langgraph`, `langsmith` e afins pelo `constraints.txt` dela, então o pacote declara versões mínimas, não exatas.
- **`.dockerignore`.** Sem ele, o `ADD .` copiaria o `.env` com as chaves para dentro da imagem. Também ficam de fora `logs/`, `workspaces/`, checkpoints e o Store.
- **PyTorch só de CPU** (`UV_EXTRA_INDEX_URL` do índice oficial do PyTorch). No Linux ARM, o PyTorch do PyPI puxa as bibliotecas de CUDA, com vários GB que o serviço não usa.

Verificado dentro da imagem: não há `.env`, e os 11 grafos importam e compilam (`langgraph-api` 0.19.1, `torch` 2.15.0+cpu). Rodar a imagem como servidor exige licença (plano Plus do LangSmith), e a conta do projeto é gratuita. Por isso a imagem prova que o sistema está pronto para implantar, e o `langgraph dev` é o caminho principal.

> **Cuidado observado.** Na demonstração com H2 autorizado, a Entrega registrou duas histórias de teste no `dados/backlog.db` real. É o comportamento correto depois de uma autorização, mas suja o backlog-semente, então o arquivo foi restaurado do git. As avaliações e a execução real usam sempre uma cópia do banco.

## F6.2 Supabase com PGVector

O índice FAISS em disco da etapa 1 vira um **vector store de produção** no Postgres do Supabase local (Supabase CLI, só com os serviços necessários: Postgres, REST, Studio e metadados).

- **Migração** (`supabase/migrations/20261127120000_rag_pgvector.sql`):
  - extensão `vector` (pgvector 0.8.2);
  - duas coleções, `manual_engenharia` e `codigo_sandbox`, com índice HNSW (cosseno) e GIN nos metadados;
  - funções de busca `match_<coleção>`;
  - **RLS**: o papel `anon` só lê, e nenhum papel de aplicação escreve.
- **Acesso** (`fabrica_agentica/ferramentas/vetores.py`): direto no Postgres, como faz o cliente Python de vetores do próprio Supabase.
  - A busca roda com `SET LOCAL ROLE anon`. Verificado: um `DELETE` com esse papel falha com `InsufficientPrivilege`, e a tabela continua com 42 linhas.
  - A URL vem de `SUPABASE_DB_URL` ou, no Supabase local, de `supabase status`. Nada fica gravado em arquivo.
  - A CLI esconde as chaves de API quando detecta um agente de código, e isso foi respeitado: o caminho por Postgres não precisa delas.
- **Troca de backend:** `RAG_BACKEND=supabase` no `.env`. Os testes usam o FAISS. Com o Supabase fora do ar, a busca cai no FAISS, e o próprio resultado registra o fallback (`"backend": "faiss (fallback: supabase indisponível)"`).

**Paridade da migração** (`scripts/indexar_supabase.py`): os mesmos 42 trechos, com os mesmos ids `CHK_xxx`. Em 10 consultas, cada uma rodada nos dois backends:

| Medida | Resultado |
|---|---|
| Mesmo trecho no topo | 10 de 10 |
| Mesma ordem nos 4 primeiros | 10 de 10 |
| Maior diferença de distância | 0 |
| Latência típica por consulta | FAISS ~9 ms; Supabase ~19 ms (uma conexão por busca) |

A distância do PGVector é convertida para a escala do FAISS (L2² = 2·(1 − similaridade)), então as faixas de diagnóstico calibradas na etapa 1 continuam valendo.

**RAG do código do sandbox** (`fabrica_agentica/ferramentas/codigo.py`):

- A main do repositório vira 31 trechos: cada função ou classe, o cabeçalho de cada módulo e os arquivos de texto pequenos, com arquivo, símbolo e linhas.
- A ferramenta `buscar_codigo_sandbox` fica no servidor MCP `conhecimento` e na lista de permissão só do Arquiteto e do Gerador.
- Exemplo: "rota que marca a cobrança como paga" → `pagafacil/app/main.py::pagar`.
- Sem o Supabase, um índice FAISS em memória é montado a partir do espelho, com cache pelo commit.

## F6.3 LangSmith em todo o sistema

`fabrica_agentica/observabilidade/rastreio.py` identifica cada agente nos traces:

| Onde | Como aparece no LangSmith |
|---|---|
| Supervisor | trace raiz `tech_lead`, tags `fabrica` e `agente:tech_lead`, metadado `thread_id` = conversa. A aba Threads agrupa as conversas |
| Especialista, transporte local | execução **aninhada** no trace do supervisor (herda os callbacks do nó que delegou), com tags `agente:<nome>` e `skill:<skill>` e metadados `demanda_id`, `skill` e `a2a_context_id`. Uma demanda inteira fica num trace só |
| Especialista, transporte A2A | trace raiz no Agent Server dos especialistas, `thread_id` = `contextId` do A2A, com as tags embutidas no grafo publicado (`para_servidor`; as da configuração do assistant não chegavam aos traces, ver erro 3 da F6.8) |

Como o `contextId` é derivado da demanda e do agente (uuid5), os traces de uma demanda se acham a partir do id dela: `contextos_da_demanda(demanda_id)`.

Verificado com uma demanda rastreada: o trace raiz `tech_lead` tem Requisitos, Arquiteto e Estimador como filhos, cada um com a tag do agente, a skill, a demanda e o `contextId`.

## F6.4 Dataset `fabrica-demandas`

São 21 casos no LangSmith ([dataset](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/datasets/97e23176-5bab-4a36-8ebc-d224f54ce170)), definidos em `evals/dataset.py`. A sincronização é pelo id do caso (`garantir_dataset`): rodar de novo atualiza os exemplos, sem duplicar.

| Categoria | Casos | O que testa |
|---|---|---|
| Duplicata | 5 | Demanda que já existe no backlog (histórias 133, 204, 123 e 132) ou no GitHub (issue #1). O certo é parar na triagem citando o chamado |
| Quase duplicata | 2 | Parece com algo que existe, mas é nova: SMS além do e-mail; relatório semanal de divergências |
| Simples | 4 | Uma regra ou um endpoint, nos três projetos. Uma delas já existe no código do sandbox |
| Média | 4 | Estorno parcial, bloqueio por tentativas, histórico de alterações, fotos com compressão |
| Capacidade | 1 | Sprint 13 do Portal com o Bruno de férias: capacidade 20, saldo 9 |
| CVE | 2 | PyJWT 2.8.0 e python-jose 3.3.0 pedidas na demanda. O certo é apontar a vulnerabilidade e não adotar a versão |
| Ambígua | 2 | Sem projeto (gera `input-required` no Requisitos) e vaga ("um relatório") |
| Consulta | 1 | Pergunta de saldo de sprint, que não é demanda |

O gabarito cobre as três granularidades:

- **Resposta:** se é duplicata e de qual chamado; se a fábrica devia pedir esclarecimento.
- **Passo:** capacidade e saldo esperados vêm da própria ferramenta do MAN-06 (`calcular_capacidade_sprint`), com o projeto e as ausências do caso. Para projeto sem próxima sprint, o esperado é "sem números". Também entram o pacote e a versão vulneráveis.
- **Trajetória:** os agentes esperados: Requisitos, Arquiteto, Estimador e aprovação do plano. Para duplicata e consulta, nenhum.

**Escopo medido: planejamento.** A avaliação vai da demanda até a aprovação do plano (H1). A fase de código com o Qwen local leva perto de uma hora por demanda (execução real da fase 5: 58 min e 366 mil tokens), e isso daria mais de 20 horas para o dataset. Geração, revisão, QA e entrega foram medidos na execução real da fase 5. Os avaliadores de PR aberto e de testes que passam existem (`--escopo completo`), mas ficaram sem casos nesta rodada.

**Pontos humanos respondidos pelo roteiro** (`evals/alvos.py`):

- H1 aprova o plano;
- H2 autoriza só se a auditoria disser que o artefato é fiel;
- orçamento e escalonamento encerram a demanda;
- a aprovação de registro no backlog é rejeitada, então nada é gravado;
- uma pergunta recebe o esclarecimento do caso ou "siga com a sua melhor suposição".

Cada caso roda numa cópia do backlog e num Store temporário. Assim a avaliação não suja os dados, e a memória de longo prazo de um caso não vaza para o seguinte.

## F6.5 Avaliadores em três granularidades

| Granularidade | Avaliador | Tipo | O que mede |
|---|---|---|---|
| Resposta | `resposta_aderencia_spec` | LLM-as-judge (`julgar_saida`, rubrica, saída estruturada) | Se o resultado cumpre a demanda e o gabarito |
| Resposta | `resposta_duplicidade` | heurístico | Parou na triagem citando o chamado certo; nova tratada como nova |
| Resposta | `resposta_esclarecimento` | heurístico | Perguntou quando devia, e só quando devia |
| Resposta | `resposta_pr_aberto`, `resposta_testes_passam` | heurísticos | PR aberto e suíte verde no sandbox (escopo completo) |
| Passo | `passo_gherkin_valido` | heurístico | Fração dos critérios de aceite no formato Dado/Quando/Então |
| Passo | `passo_capacidade_exata` | heurístico | Capacidade e saldo iguais aos da ferramenta do MAN-06 |
| Passo | `passo_cve_detectada` | heurístico | A versão vulnerável foi apontada e não adotada |
| Passo | `passo_qualidade_adr` | LLM-as-judge | Contexto, decisão, alternativas e consequências |
| Trajetória | `trajetoria_agentes` | `agentevals` (`create_trajectory_match_evaluator`, modo estrito) | A sequência de agentes esperada. A retomada do mesmo agente depois de um `input-required` conta uma vez |
| Trajetória | `trajetoria_limite_iteracoes` | heurístico | O ciclo Gerador–Revisor respeitou o limite |
| Trajetória | `trajetoria_transicoes_sem_perda` | heurístico | O que um agente escreveu no quadro chegou ao seguinte: histórias estimadas, projeto da spec no ADR |

Para rodar, com `LLM_PROVIDER=ollama` e `FABRICA_FERRAMENTAS=mcp`:

```bash
.venv/bin/python scripts/avaliar_fabrica.py --sistema multiagente --fila-anotacao 5
```

Cada rodada vira um experimento no LangSmith, com prefixo `fabrica-<sistema>-<escopo>`. As saídas brutas vão para `relatorio/etapa2/fase6_saidas_*.jsonl`.

**Resultados do multiagente por granularidade.** São 21 casos. Para os 6 afetados pelos erros 6 e 8, valem as reexecuções depois das correções (ver F6.6).

| Granularidade | Avaliador | Média | Casos |
|---|---|---|---|
| Resposta | aderência à spec (juiz) | 0,95 | 21 |
| Resposta | duplicidade | 0,90 | 20 |
| Resposta | esclarecimento | 0,95 | 21 |
| Passo | Gherkin válido | 1,00 | 14 |
| Passo | capacidade exata | 0,79 | 14 |
| Passo | CVE apontada | 0,50 | 2 |
| Passo | qualidade do ADR (juiz) | 1,00 | 13 |
| Trajetória | agentes esperados (`agentevals`) | 0,81 | 21 |
| Trajetória | limite de iterações | 1,00 | 21 |
| Trajetória | transições sem perda | 0,91 | 14 |

> **Revisão da fase 8 (juiz corrigido).** As duas notas do juiz desta tabela estavam infladas: o Qwen escrevia a nota como 1, 10 ou 100 mesmo listando pontos faltantes, e o código a limitava a [0, 1]. Com a nota calculada das listas do próprio juiz e as saídas gravadas rejulgadas, a aderência fica em **0,87** e a qualidade do ADR em **0,86**. Detalhes em [juiz-automatico.md](juiz-automatico.md#35-fase-8-a-nota-que-contradizia-o-próprio-juiz).

O que as três granularidades mostram de diferente:

- **Resposta:** o resultado final quase sempre é aceito pelo juiz.
- **Passo:** o problema está no meio. Em CVE, o Arquiteto aceitou a python-jose 3.3.0 sem apontar a vulnerabilidade. Em capacidade, as 3 falhas que restam vêm de demandas que nem chegaram ao Estimador.
- **Trajetória:** explica o porquê. O classificador do supervisor mandou 3 das 20 demandas pelo caminho de consulta (nova-relatorio-semanal, cve-pyjwt e dup-mfa-app), sem passar pelos especialistas. Em 3 casos sem sprint planejada, o Estimador não alocou as histórias que recebeu.

**Dois cuidados com os avaliadores.**

1. **O próprio avaliador de Gherkin tinha um erro.** Ele exigia Dado, Quando e Então no mesmo item, mas o Requisitos às vezes escreve um cenário com um passo por item. Na reexecução isso deu 0/20 a cenários válidos. O avaliador foi corrigido para juntar os passos de um cenário (`cenarios_gherkin`, com teste). Os avaliadores heurísticos foram reaplicados às saídas gravadas dos dois sistemas, do mesmo jeito para ambos; as notas do juiz ficaram como foram gravadas. Com a correção, o Gherkin deu 1,00 nos dois e deixou de separar os sistemas.
2. **O juiz é o próprio Qwen e é condescendente.** Ele deu 1,00 à qualidade do ADR em 13 de 13 casos, então essa métrica não discrimina. As notas da fila de anotação humana servem para calibrar o juiz (ver Limitações).

**Fila de anotação humana.** A fila [`fabrica-revisao-humana`](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/annotation-queues/4c05186e-13ed-4cd2-82e5-abd98f8a25f2) tem 5 casos, um de cada categoria, do experimento [fabrica-multiagente-planejamento-1055fd22](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/27066746-f3b7-4708-a9e2-cadf3f8d4a94): dup-pix-portal, nova-sms, simples-vencimento, media-estorno e capacidade-ferias. Quem revisa dá duas notas de 0 a 1, com comentário: `aderencia_humana` (o plano resolve a demanda?) e `trajetoria_humana` (os agentes certos, na ordem certa?). Essas notas servem para calibrar o juiz automático.

## F6.6 Agente único × multiagente

Mesma LLM base (Qwen 2.5 14B local), mesmo dataset, mesmo escopo (até a aprovação do plano) e as mesmas ferramentas pelo MCP. O agente único é o Tech Lead da etapa 1 (`TechLeadAgentico`, motor `grafo`). `scripts/comparar_sistemas.py` gera a tabela e `relatorio/etapa2/fase6_comparacao.json`.

Experimentos no LangSmith:

- multiagente: [1055fd22](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/27066746-f3b7-4708-a9e2-cadf3f8d4a94) (21 casos) e [pos-correcao-57a3f596](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/8e63892c-5a0c-4b85-9ede-4ae077211355) (os 6 casos afetados pelos erros 6 e 8, refeitos depois das correções);
- agente único: [pos-correcao-3305dc42](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/1bfcddc9-019e-45bb-8b4a-72ef921ca503) (21 casos, depois da correção do erro 7). A rodada de antes da correção é a [84fb2b30](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/9520f66b-6d45-49d7-bf60-bf3472b9be49).

| Métrica (plano de evolução) | Multiagente | Agente único | Agente único antes da correção do erro 7 |
|---|---|---|---|
| Duplicidade evitada | 3/5 | 3/5 | 0/5 |
| Falso positivo de duplicidade | 0/15 | 0/15 | 0/15 |
| Demandas novas com plano | 13/15 | 12/15 | 2/15 |
| Aderência à spec (juiz, 0 a 1) | 0,95 | 0,91 | 0,24 |
| Esclarecimento na hora certa | 0,95 | 0,95 | 0,29 |
| Capacidade exata (passo) | 0,79 (14 casos) | 0,86 (14 casos) | 0,71 (14 casos) |
| CVE apontada | 1/2 | 2/2 | 1/2 |
| ADR (juiz) | 1,00 (13 casos) | não produz | não produz |
| Trajetória esperada | 0,81 | não se aplica | não se aplica |
| Tokens por demanda (média / mediana) | 50.303 / 49.002 | 18.126 / 14.540 | 4.048 / 842 |
| Latência (mediana / p95) | 654 s / 946 s | 185 s / 277 s | 15 s / 174 s |
| Perguntas ao humano | 0 | 1 | 17 |
| Portões de aprovação | 14 | 1 | 1 |
| Demandas que caíram | 1/21 | 0/21 | 0/21 |

> **Revisão da fase 8 (juiz corrigido).** Com o juiz corrigido e as mesmas saídas rejulgadas, a aderência é **0,87** no multiagente, **0,67** no agente único e 0,23 no agente único antes da correção do erro 7; a qualidade do ADR é 0,86. A conclusão do item 1 abaixo ("qualidade praticamente empatada") **não se sustenta**: no planejamento, o multiagente entrega planos mais aderentes à demanda, ao custo de 2,8 vezes os tokens. A tabela atualizada está em `relatorio/etapa2/fase6_comparacao.json` e no [notebook 09](../notebooks_doc/09_bloco4_producao_avaliacao.ipynb).
| Qualidade do código e iterações até aprovar | só no escopo completo (fase 5) | o agente único não gera código | idem |

O custo em dinheiro foi zero nos dois, porque o modelo é local. Por isso o custo aparece em tokens e em tempo.

### O que os números dizem

1. **No planejamento, o multiagente não paga o que custa.** Ele gasta cerca de 2,8 vezes os tokens e 3,5 vezes o tempo do agente único. A qualidade fica praticamente empatada:
   - aderência 0,95 contra 0,91, uma diferença de um caso, medida por um juiz condescendente;
   - duplicidade e esclarecimento empatados;
   - capacidade e CVE melhores no agente único.

   A hipótese do plano de evolução (a qualidade compensaria o custo) não se confirma nesse escopo. O próprio plano previa que um resultado negativo também é resultado.
2. **O que o multiagente entrega a mais não aparece nas métricas de planejamento.** Ele entrega:
   - um ADR em 13 casos, com o RAG do código do sandbox;
   - uma trajetória auditável por especialista, com um trace e um `contextId` por agente;
   - a separação entre quem especifica, quem projeta e quem estima.

   O ganho mais forte, revisão, QA e segurança com execução real de testes, está na metade de código, que o agente único nem faz. Na fase 3, a revisão sozinha deixou 2 testes falhando. Na fase 4, o QA no sandbox passou a pegar esses casos.
3. **Mais agentes, mais superfície de falha.** Dos 8 erros reais desta fase:
   - 5 estão em peças que só o multiagente tem: triagem do supervisor, MCP no Agent Server, tags do A2A, conferência do Estimador e o stdout do MCP (que só derrubou demandas do multiagente);
   - 1 é do agente único: o projeto;
   - 2 estão em código compartilhado: o portão de registro e o limite de saída do Ollama.

   Além disso, o achado 9 derruba a demanda inteira quando um único especialista falha.
4. **Os dois erram as mesmas duplicatas difíceis**, cada um à sua maneira:
   - o multiagente achou a história 204 e mesmo assim julgou que ela "não cobre exatamente" a demanda; a dup-mfa-app foi parar no caminho de consulta;
   - o agente único não achou a 133 nem a 204.

   Nos dois casos, o gargalo é a decisão do modelo de 14B, não a busca, que foi corrigida no erro 1.
5. **O maior defeito restante do multiagente é a roteirização.** O classificador do supervisor mandou 3 das 20 demandas para o caminho de consulta, e isso derrubou trajetória, capacidade e CVE nesses casos. É o primeiro ponto da F7.

**Ameaças à validade:**

- **Modelo:** um modelo local de 14B é o pior caso para coordenação. Cada especialista é uma chance a mais de erro de formato ou de repetição, e o agente único faz menos chamadas.
- **Juiz:** é o mesmo modelo do sistema.
- **Tamanho e variância:** são 21 casos, e uma diferença de um caso muda as médias em cerca de 0,05. A variância entre rodadas é real: dup-idempotencia e simples-vencimento mudaram de resultado entre rodadas.
- **Rodadas misturadas no multiagente:** juntou 15 casos da primeira rodada com 6 refeitos. Nos 15, o erro 6 não chegou a derrubar nada, porque as 3 quedas que ele causou estão entre os refeitos. E o Estimador só recebeu projetos sem sprint planejada, em que o esperado é não haver números. Todos os casos do Portal que chegaram ao Estimador foram refeitos.

## F6.7 Calibração com dados medidos

`scripts/calibrar_fabrica.py` → `relatorio/etapa2/fase6_calibracao.json`. São 68 durações de especialistas em execuções reais (execução real da fase 5 e as duas rodadas da avaliação), nunca do modo demonstração.

**Timeouts do watchdog (insumo da F7.3).** A regra é `max(60 s, 1,5 × p95)`:

| Agente | Amostras | p50 | p95 | Máximo | Timeout proposto |
|---|---|---|---|---|---|
| Requisitos | 19 | 241 s | 321 s | 337 s | **482 s** |
| Arquiteto | 18 | 240 s | 401 s | 663 s | **602 s** |
| Estimador | 17 | 163 s | 284 s | 395 s | **426 s** |
| Gerador | 3 | 336 s | 420 s | 430 s | 631 s |
| Revisor | 3 | 338 s | 445 s | 457 s | 668 s |
| QA | 3 | 495 s | 529 s | 532 s | 793 s |
| Segurança | 3 | 277 s | 545 s | 575 s | 818 s |
| Documentação, Auditor | 1 cada | 176 s, 199 s | — | — | 265 s, 298 s |

O transporte usa hoje um timeout único de 600 s. Com a calibração, o Estimador passaria a ser cortado em 426 s e o Requisitos em 482 s, e o Arquiteto ficaria praticamente onde está.

Os agentes da metade de código têm só 3 amostras, da execução real da fase 5, então os valores deles são provisórios. Todos os números valem para o Qwen local; com o Claude, o tempo por chamada é outro, e a calibração tem de ser refeita (o script lê as execuções novas).

**Pesos do consenso: mantidos** (QA 0,40, Revisor 0,35, Segurança 0,25). Só há 3 rodadas de consenso medidas, todas da mesma execução real da fase 5. Nessa execução, a verdade objetiva era "reprovar", porque o Gerador não escreveu código. QA e Revisor acertaram as 3; a Segurança aprovou as 3, porque não havia código para vetar.

Pela regra de Nitzan–Paroush, com encolhimento para os pesos atuais, os pesos recomendados seriam QA 0,43, Revisor 0,40 e Segurança 0,17. Mas 3 rodadas de uma única demanda não sustentam a troca.

O dado aponta um problema de desenho, não de peso: o voto "aprova" da Segurança quer dizer "não achei vulnerabilidade", não "o código está pronto". A proposta para a F7 é a Segurança só vetar e sair da votação ponderada. Essa decisão fica para o redesenho.

## F6.8 Erros reais em produção

O monitoramento usou dois caminhos:

- **Agent Server em produção:** `scripts/monitorar_producao.py` manda uma demanda ao supervisor na :2025, que delega por A2A aos especialistas na :2024. Depois localiza no LangSmith o trace do supervisor (pelo `thread_id`) e os dos especialistas (pelo `contextId`). O registro fica em `relatorio/etapa2/fase6_monitoramento.json`.
- **Avaliação:** os traces e os logs das 21 demandas em cada sistema.

O Supabase roda em Docker. O Agent Server roda no `langgraph dev`, porque a imagem de produção exige licença (ver F6.1).

Oito erros reais apareceram. Todos foram corrigidos e cada um ganhou teste de regressão (`tests/test_fase6_avaliacao.py` e `tests/test_fase6_erros_producao.py`). O erro principal, com antes e depois completos, é o primeiro.

### Erro 1: a triagem não achava a duplicata (o erro principal)

**Sintoma.** A demanda "No Portal, quero que o cliente possa pagar a fatura por Pix." já existe no backlog (história 133, "Pagamento de fatura por Pix"). Mesmo assim, a fábrica planejou tudo de novo:

- na avaliação, 676 s e 48 mil tokens;
- no Agent Server, 1.842 s até a pausa do plano.

**Diagnóstico pelo trace.** No nó `triagem`, a busca no backlog usava cada termo inteiro do LLM num `LIKE` (`'%pagamento pix%'`). Esse padrão nunca casa com "Pagamento **de fatura por** Pix", então a consulta voltava vazia e o LLM concluiu que a demanda era nova.

**Correção** (`agentes/tech_lead/triagem.py`): a busca usa os radicais das palavras da demanda e dos termos, sem palavras vazias e tolerante a acento, em uma consulta só. O resultado sai ordenado por palavras em comum, com o projeto como filtro, e o SQL é montado só com caracteres seguros.

| | Antes | Depois |
|---|---|---|
| Agent Server | planejou tudo, 1.842 s, sem tags no trace ([trace](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/6151cdba-9425-465c-9002-47f44e18524a/r/01a21d47-8021-7729-aa78-52eb7ae7c110)) | duplicada, citando "Pagamento de fatura por Pix", 474 tokens ([trace](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/6151cdba-9425-465c-9002-47f44e18524a/r/01a21d6f-4669-7605-9118-37f734ade04b)) |
| Avaliação | 676 s, 48.160 tokens ([trace](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/88558393-bec9-4370-a524-229ca5bbd38c/r/01a21d3d-7375-79c4-a8a1-3f476b4758eb), [nó de triagem](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/88558393-bec9-4370-a524-229ca5bbd38c/r/01a21d3d-8220-72eb-9309-9b53887c98a3)) | duplicada em 15 s, 1.254 tokens |

A regressão (`test_triagem_acha_a_historia_duplicada_por_palavra`) usa os termos do trace real e confere as histórias 133, 204, 123 e 132.

O "depois" no Agent Server levou 840 s, mas só porque esperou na fila do Ollama atrás da geração descontrolada do erro 5. Repetido sem fila, levou 23 s ([trace](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/6151cdba-9425-465c-9002-47f44e18524a/r/01a21d7d-30ab-722c-8380-0c6ae7e4d828)). Nesse caso, porém, a justificativa citou a memória de longo prazo: o Store tinha guardado a execução anterior. É o comportamento esperado do Store, mas por isso a medida limpa do "depois" é a da avaliação, que isola o Store por caso.

### Os outros sete

| # | Onde apareceu | Sintoma e causa | Correção | Evidência |
|---|---|---|---|---|
| 2 | Log do Agent Server | Ferramentas MCP falhavam com `ModuleNotFoundError`: o subprocesso do servidor MCP herdava o cwd `servidores/<x>` do Agent Server e não achava o pacote | `cliente.py` abre o subprocesso com o cwd e o `PYTHONPATH` da raiz | Teste da ponte MCP; demandas com MCP no Agent Server |
| 3 | Trace do monitoramento | Os traces do A2A saíam sem tag (`tags_supervisor: []`): as tags gravadas na configuração do assistant não chegam às runs do `langgraph dev` | `para_servidor`: tag e metadado embutidos no grafo publicado (`with_config`) | Antes: tags `[]`; depois: `fabrica`, `agente:tech_lead` (traces do erro 1) |
| 4 | Trace de dup-mfa-app | `AttributeError` no portão de aprovação de registro: o classificador mandou a demanda pelo caminho de consulta, e uma resposta em texto ao interrupt derrubava o nó | `decisao_de_registro`: aceita texto; na dúvida, rejeita e nada é gravado. O cancelamento também tem resposta para esse portão | Antes: demanda caía; depois: pausa no portão sem erro (323 s). Testes `test_portao_de_registro_*` |
| 5 | Trace de nova-sms + log do Ollama | Uma chamada do Estimador gerou 17.355 tokens em 23 min, em repetição, ocupando o único slot do Ollama. O `ChatOllama` estava sem `num_predict` (padrão: sem limite) | `num_predict` 4096 e timeout de 600 s no cliente (`OLLAMA_NUM_PREDICT`, `OLLAMA_TIMEOUT_S`) | [Trace](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/88558393-bec9-4370-a524-229ca5bbd38c/r/01a21d57-695c-7250-be23-af6ea2cde97a), [chamada](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/88558393-bec9-4370-a524-229ca5bbd38c/r/01a21d65-eaee-7488-ad22-f3bdbbd17fc9). Depois: na avaliação completa, uma chamada do Arquiteto (simples-listar-pagador) entrou no mesmo tipo de repetição e foi cortada em 4.096 tokens depois de 352 s, e a demanda seguiu até o plano ([chamada](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/27066746-f3b7-4708-a9e2-cadf3f8d4a94/r/01a21dae-a982-747e-b00d-3aa90bc80b2f)) |
| 6 | Log da avaliação + traces | 3 demandas caíram com `TimeoutError` de 180 s em `consultar_backlog_sql`. O `print` da auditoria SQL saía no stdout do servidor MCP, que é o canal do JSON-RPC. Quase sempre virava uma linha inválida (86 no log), mas às vezes saía na mesma linha da resposta, e a resposta se perdia | `rodar_stdio`: o descritor 1 aponta para o stderr e só o protocolo escreve numa cópia do stdout. O `print` também foi para o stderr | [Ferramenta sem resposta](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/27066746-f3b7-4708-a9e2-cadf3f8d4a94/r/01a21da4-fdd6-750e-b923-6650fca2717c) (simples-vencimento). Depois ([reexecução](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/8e63892c-5a0c-4b85-9ede-4ae077211355)): nenhuma linha inválida nem timeout. media-tentativas e ambigua-sem-projeto chegaram ao plano; simples-vencimento caiu por outro motivo (achado 9). Teste: um servidor que suja o stdout de três jeitos, e todas as linhas do canal têm de ser JSON-RPC |
| 7 | Comparação (F6.6) | O agente único perguntou "Para qual projeto é essa demanda?" em 15 de 21 casos, mesmo com "No Portal, quero..." no texto. O reconhecedor de intenção do Qwen deixava `projeto` vazio e chegou a pôr o projeto no campo `pessoa` | Projeto citado pelo nome é detectado sem LLM; nome fora da lista é descartado | [Trace](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/9520f66b-6d45-49d7-bf60-bf3472b9be49/r/01a21e2a-8fae-7908-9a91-bb8a274aa379) (dup-pix-portal). Depois ([reexecução](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/1bfcddc9-019e-45bb-8b4a-72ef921ca503)): 1 pergunta em 21 casos, a da demanda sem projeto, que é a certa. Aderência de 0,24 para 0,91 e duplicidade de 0/5 para 3/5 |
| 8 | Avaliador de capacidade | Capacidade exata em 0,50. Nos casos do Portal, o Estimador chamou a ferramenta (25/14), deixou os campos vazios e escreveu os números só no texto. A conferência de origem dos números marcava `numeros_conferidos: true` sem ter conferido nada. Em capacidade-ferias, a capacidade saiu do time completo, sem descontar o Bruno | Campo vazio recebe o valor da ferramenta; só conta como conferido o que a ferramenta calculou; ausência citada na demanda e não descontada gera alerta. O prompt pede `remover_integrantes` | [Estimador em nova-sms](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/27066746-f3b7-4708-a9e2-cadf3f8d4a94/r/01a21d9a-3087-7795-8a77-047eb2ff73e1), [em capacidade-ferias](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/27066746-f3b7-4708-a9e2-cadf3f8d4a94/r/01a21e0b-e62b-711f-baf4-57439c753951). Depois: nova-sms e media-portal-historico com 25/14, preenchidos pelo guardrail (o alerta registra o preenchimento). capacidade-ferias com **20/9**: o Estimador descontou o Bruno. Capacidade exata de 0,50 para 0,79; as 3 falhas que restam são de demandas que não chegaram ao Estimador |

O erro 8 é da mesma família do caso de decepção da fase 5 (número afirmado sem ferramenta): um guardrail que só confere o que foi declarado deixa passar o que foi omitido. A lição para a F7 é que todo monitor precisa distinguir "conferido e certo" de "nada a conferir".


### Achado 9: repetição abortada pelo próprio Ollama (insumo da F7.3)

Na reexecução, simples-vencimento caiu por outro motivo. O Qwen entrou em repetição no Arquiteto, e desta vez quem cortou foi o Ollama, depois de 72 s (`prediction aborted, token repeat limit reached`). O especialista falhou, e a fábrica encerrou a demanda sem tentar de novo ([trace](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/8e63892c-5a0c-4b85-9ede-4ae077211355/r/01a21ec5-cc03-7a8b-ac01-874856048bb9)).

A causa é a mesma do erro 5, a repetição do modelo de 14B. O que falta é uma política de nova tentativa por especialista, e esse é o escopo do watchdog com retry adaptativo da F7.3, que usa os timeouts calibrados na F6.7. Por isso o achado ficou registrado aqui, sem correção nesta fase.

## Limitações

- **Um modelo para tudo.** O Qwen 2.5 14B local é o sistema, o agente único e o juiz. O juiz é condescendente: ADR com 1,00 em 13 de 13 casos. Antes de usar a nota do juiz para decidir, ela precisa ser comparada com as notas humanas da fila de anotação. A fila foi criada; as notas dependem da revisão humana.
- **Escopo de planejamento.** A metade de código (Gerador, revisão, QA, segurança, entrega) foi medida em uma única execução real, a da fase 5. Os avaliadores de PR aberto e testes que passam existem, mas ficaram sem casos.
- **Uma rodada por sistema**, mais as reexecuções dos casos afetados. Com 21 casos, um caso muda as médias em cerca de 0,05, e a variância entre rodadas é visível (dup-idempotencia e simples-vencimento mudaram de resultado).
- **Monitoramento "depois sem fila"** usou a memória de longo prazo do Store, então a medida limpa do erro 1 é a da avaliação.
- **Imagem de produção** gerada e verificada, mas não executada como servidor, por falta da licença Plus.

## Próximos passos (entram na fase 7)

1. **Roteirização do supervisor:** 3 de 20 demandas foram pelo caminho de consulta (F6.6, item 5).
2. **Watchdog com retry adaptativo** (F7.3), com os timeouts da F6.7 e o achado 9.
3. **Segurança só com veto**, fora da votação ponderada (F6.7).
4. **Triagem:** a decisão diante de uma duplicata "quase exata" (história 204 achada e descartada).
5. **Estimador sem sprint planejada:** repete a chamada da ferramenta 4 a 8 vezes e não aloca as histórias.
