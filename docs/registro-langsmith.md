# Registro de avaliação e monitoramento no LangSmith

Entregável 3 do enunciado (F8.3): o dataset de avaliação, os avaliadores, o relatório de performance do sistema
multiagente em mais de uma granularidade e a evidência de tracing do erro de produção diagnosticado e corrigido.

Conta gratuita do LangSmith, organização do projeto. Os links abaixo abrem para quem tiver acesso à organização. A
exportação completa, feita pela API em modo só leitura, está em
[`relatorio/etapa2/fase8_langsmith.json`](../relatorio/etapa2/fase8_langsmith.json) e é refeita com
`.venv/bin/python scripts/exportar_langsmith.py`.

## 1. Projeto de tracing

| Item | Valor |
|---|---|
| Projeto | [`ai-software-factory`](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/6151cdba-9425-465c-9002-47f44e18524a) |
| Supervisor | trace raiz `tech_lead`, tags `fabrica` e `agente:tech_lead`, metadado `thread_id` (a aba Threads agrupa as conversas) |
| Especialista, transporte local | execução aninhada no trace do supervisor, com tags `agente:<nome>` e `skill:<skill>` e metadados `demanda_id`, `skill` e `a2a_context_id` |
| Especialista, transporte A2A | trace raiz no Agent Server dos especialistas, `thread_id` = `contextId` do A2A, tags embutidas no grafo publicado |
| Código | [`fabrica_agentica/observabilidade/rastreio.py`](../fabrica_agentica/observabilidade/rastreio.py) |

## 2. Dataset `fabrica-demandas`

[Dataset no LangSmith](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/datasets/97e23176-5bab-4a36-8ebc-d224f54ce170):
21 exemplos, definidos em [`evals/dataset.py`](../evals/dataset.py) e sincronizados pelo id do caso.

| Categoria | Exemplos | O que testa |
|---|---|---|
| duplicata | 5 | demanda que já existe no backlog ou no GitHub: o certo é parar na triagem citando o chamado |
| quase duplicata | 2 | parece com algo que existe, mas é nova |
| simples | 4 | uma regra ou um endpoint; uma delas já existe no código do sandbox |
| média | 4 | estorno parcial, bloqueio por tentativas, histórico de alterações, fotos com compressão |
| capacidade | 1 | sprint 13 do Portal com o Bruno de férias: capacidade 20, saldo 9 |
| CVE | 2 | PyJWT 2.8.0 e python-jose 3.3.0 pedidas na demanda: o certo é apontar a vulnerabilidade e não adotar |
| ambígua | 2 | sem projeto (o Requisitos pergunta) e vaga ("um relatório") |
| consulta | 1 | pergunta de saldo, que não é demanda |

O gabarito de cada exemplo cobre as três granularidades: resposta (duplicata e qual chamado; se devia perguntar), passo
(capacidade e saldo calculados pela própria ferramenta do MAN-06; pacote e versão vulneráveis) e trajetória (os agentes
esperados).

## 3. Avaliadores

| Granularidade | Avaliador | Tipo |
|---|---|---|
| Resposta | `resposta_aderencia_spec` | LLM-as-judge ([documento do juiz](juiz-automatico.md)) |
| Resposta | `resposta_duplicidade`, `resposta_esclarecimento` | heurísticos |
| Resposta | `resposta_pr_aberto`, `resposta_testes_passam` | heurísticos (escopo completo) |
| Passo | `passo_gherkin_valido`, `passo_capacidade_exata`, `passo_cve_detectada` | heurísticos |
| Passo | `passo_qualidade_adr` | LLM-as-judge |
| Trajetória | `trajetoria_agentes` | `agentevals` (`create_trajectory_match_evaluator`, modo estrito) |
| Trajetória | `trajetoria_limite_iteracoes`, `trajetoria_transicoes_sem_perda` | heurísticos |
| Humano | `aderencia_humana`, `trajetoria_humana` | fila de anotação (seção 5) |

Código: [`evals/avaliadores.py`](../evals/avaliadores.py). Execução: `scripts/avaliar_fabrica.py`, que cria um
experimento por rodada com o prefixo `fabrica-<sistema>-<escopo>`.

## 4. Experimentos

Todos com o Qwen 2.5 14B local (Ollama) como sistema e como juiz, escopo planejamento (da demanda até a aprovação do
plano), ferramentas pelo MCP e RAG no Supabase. As médias abaixo são as gravadas no LangSmith na hora de cada rodada.

| Experimento | Data | Casos | O que é | Situação |
|---|---|---|---|---|
| [fabrica-multiagente-planejamento-8c3c6341](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/3ccdddd6-b504-4252-aa02-de4899f13b11) | 27/11 13:40 | 1 | teste do encanamento | descartado |
| [fabrica-multiagente-planejamento-bbf9a895](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/88558393-bec9-4370-a524-229ca5bbd38c) | 27/11 13:41 | 6 | primeira rodada, interrompida para corrigir os erros 1 e 5 | **traces do erro 1 (antes)** |
| [fabrica-multiagente-planejamento-1055fd22](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/27066746-f3b7-4708-a9e2-cadf3f8d4a94) | 27/11 14:52 | 21 | **multiagente, fase 6** | válido (fila de anotação vem daqui) |
| [fabrica-agente_unico-planejamento-84fb2b30](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/9520f66b-6d45-49d7-bf60-bf3472b9be49) | 27/11 18:00 | 21 | agente único, antes da correção do erro 7 | válido (coluna "antes") |
| [fabrica-agente_unico-planejamento-pos-correcao-9acdc46d](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/8f9770ac-f0ab-4dfa-8372-ad8958149f13) | 27/11 18:54 | 9 | rodada interrompida | substituído pelo seguinte |
| [fabrica-agente_unico-planejamento-pos-correcao-3305dc42](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/1bfcddc9-019e-45bb-8b4a-72ef921ca503) | 27/11 19:39 | 21 | **agente único**, depois da correção do erro 7 | válido |
| [fabrica-multiagente-planejamento-pos-correcao-57a3f596](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/8e63892c-5a0c-4b85-9ede-4ae077211355) | 27/11 20:40 | 6 | multiagente, os 6 casos afetados pelos erros 6 e 8, refeitos | válido (substitui esses casos) |
| [fabrica-multiagente-planejamento-fase7-7df2b970](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/72649526-3caa-4de2-b363-83a8eca39c2b) | 27/11 22:44 | 21 | **multiagente, versão da fase 7** | válido |
| [fabrica-multiagente-planejamento-fase7_pos-correcao-cve-95e5cab3](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/559b6bd8-4d4c-4c6a-81e5-8eba8fe530ba) | 28/11 02:50 | 2 | os 2 casos de CVE, depois da correção do Arquiteto | válido (substitui esses casos) |

**Diferença entre as médias do LangSmith e as dos relatórios.** O LangSmith guarda as notas como foram dadas na hora.
Depois disso, dois avaliadores foram corrigidos, e as notas foram reaplicadas às saídas gravadas
(`relatorio/etapa2/fase6_saidas_*.jsonl`), do mesmo jeito para todos os sistemas:

1. **Gherkin (fase 6):** o avaliador exigia Dado, Quando e Então no mesmo item; os heurísticos são reaplicados por
   `scripts/comparar_sistemas.py`.
2. **Juiz (fase 8):** o Qwen escrevia nota 1 com `aderente: false` e pontos faltantes. A nota passou a ser calculada
   das listas do próprio juiz, e as saídas gravadas foram rejulgadas por `scripts/rejulgar_saidas.py`
   ([`relatorio/etapa2/fase8_rejulgamento.json`](../relatorio/etapa2/fase8_rejulgamento.json)). Detalhes no
   [documento do juiz](juiz-automatico.md).

O relatório de performance por granularidade, com as notas reaplicadas, está no
[notebook 09](../notebooks_doc/09_bloco4_producao_avaliacao.ipynb) (seções 5 e 6) e no relatório técnico.

## 5. Fila de anotação humana

[`fabrica-revisao-humana`](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/annotation-queues/4c05186e-13ed-4cd2-82e5-abd98f8a25f2):
5 casos do experimento 1055fd22, um de cada categoria (nova-sms, capacidade-ferias, dup-pix-portal,
simples-vencimento, media-estorno). Quem revisa dá duas notas de 0 a 1, com comentário: `aderencia_humana` (o plano
resolve a demanda?) e `trajetoria_humana` (os agentes certos, na ordem certa?).

A F6.5 criou a fila só com a descrição, e o painel de revisão não mostrava onde dar a nota. Em 28/11,
[`scripts/configurar_revisao_humana.py`](../scripts/configurar_revisao_humana.py) criou as chaves `aderencia_humana` e
`trajetoria_humana` (contínuas, de 0 a 1) e gravou na fila as instruções e os dois itens da rubrica, obrigatórios, com
o critério de 0, 0,5 e 1. Para revisar: **Annotation Queues** → `fabrica-revisao-humana` → em cada caso, as duas notas
e o comentário → **Next** (no último, **Done**).

**Situação em 28/11/2026: as notas humanas ainda não foram dadas.** A fila, a rubrica e o procedimento de calibração
do juiz contra elas estão prontos (`scripts/calibrar_juiz.py`, descrito no documento do juiz).

## 6. Erro de produção diagnosticado e corrigido, com tracing

Erro 1 da [fase 6](fase6-avaliacao-producao.md#erro-1-a-triagem-não-achava-a-duplicata-o-erro-principal): a demanda
"No Portal, quero que o cliente possa pagar a fatura por Pix." já existe no backlog (história 133), e a fábrica
planejava tudo de novo. Árvore dos traces exportada pela API:

| | Trace | O que a árvore mostra |
|---|---|---|
| **Antes** | [tech_lead, 1.842 s](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/6151cdba-9425-465c-9002-47f44e18524a/r/01a21d47-8021-7729-aa78-52eb7ae7c110) | `triagem` (49 s) com **três** `consultar_backlog_sql`, uma por termo inteiro do LLM (`'%pagamento pix%'`...), todas vazias; depois `delegar_requisitos` (252 s), `delegar_arquiteto` (563 s) e `delegar_estimador` (737 s), até o H1. O trace também não tem tags: é o erro 3, corrigido em seguida |
| **Depois** | [tech_lead, 841 s](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/6151cdba-9425-465c-9002-47f44e18524a/r/01a21d6f-4669-7605-9118-37f734ade04b) | `triagem` com **uma** `consultar_backlog_sql` por radical (pagame, pix, fatura, pagar), que acha a história 133; direto para `consolidar` (duplicada). Os 818 s estão no `classificar`, esperando na fila do Ollama atrás da geração descontrolada do erro 5 |
| **Depois, sem fila** | [tech_lead, 23 s](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/6151cdba-9425-465c-9002-47f44e18524a/r/01a21d7d-30ab-722c-8380-0c6ae7e4d828) | a mesma árvore em 23 s, com as tags `fabrica` e `agente:tech_lead` |

Na avaliação, o mesmo caso passou de 676 s e 48.160 tokens para 15 s e 1.254 tokens
([trace antes](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/88558393-bec9-4370-a524-229ca5bbd38c/r/01a21d3d-7375-79c4-a8a1-3f476b4758eb),
[nó de triagem](https://smith.langchain.com/o/8e3df3dc-aeb3-41c4-8f3e-b27102cbb2dd/projects/p/88558393-bec9-4370-a524-229ca5bbd38c/r/01a21d3d-8220-72eb-9309-9b53887c98a3)).
Os traces dos outros sete erros da fase 6 estão na tabela da
[F6.8](fase6-avaliacao-producao.md#os-outros-sete); os da comparação de frameworks (o laço de 18 execuções do QA e a
proteção agindo) estão na [F7.6](fase7-redesenho-pattern-first.md#f76-comparação-de-frameworks-a-célula-de-qualidade-em-langgraph-e-em-crewai).
