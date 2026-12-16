# Juiz automático (LLM-as-judge): como funciona, como foi implementado e como foi desenvolvido

Item 6 das pendências do [planejamento](plano-implementacao.md#9-pré-requisitos-e-pendências). O juiz automático é a
skill `julgar_saida` do agente Avaliador / Auditor. Ele dá a nota dos dois critérios de avaliação que não têm verdade
calculável, a aderência da resposta à demanda e a qualidade do ADR. Todos os outros avaliadores da fábrica são
heurísticos.

## 1. Como funciona

### 1.1 Onde o juiz entra e onde não entra

A avaliação usa 12 avaliadores em três granularidades ([F6.5](fase6-avaliacao-producao.md#f65-avaliadores-em-três-granularidades)).
A regra de escolha foi: **onde existe verdade calculável, o avaliador é heurístico**. Duplicata, capacidade, CVE,
formato Gherkin, limite de iterações, transições e trajetória têm resposta certa no gabarito ou numa ferramenta
determinística, e um juiz ali só acrescentaria custo e viés. O juiz entra em dois avaliadores:

| Avaliador | Granularidade | Critério (`RUBRICAS`) | O que o juiz recebe |
|---|---|---|---|
| `resposta_aderencia_spec` | resposta final | `aderencia` | a demanda, a referência do gabarito e tudo o que a fábrica produziu num texto só (`_texto_da_saida`: resposta, triagem, especificação, ADR, estimativa, pareceres, consenso, código e auditoria), até 12 mil caracteres |
| `passo_qualidade_adr` | passo (o Arquiteto) | `adr` | a demanda, a referência e o ADR em JSON. Só no multiagente e só quando há ADR |

Ele **não** entra no fluxo da fábrica. No fluxo, o mesmo agente usa a outra skill, `auditar_fidelidade`, que confere
instrução por instrução com evidência antes do H2 (fase 5). O juiz é offline: avalia saídas gravadas.

### 1.2 O que o juiz responde

Saída estruturada `JulgamentoSaida` (Pydantic, `with_structured_output(method="json_schema")`):

| Campo | Tipo | Conteúdo |
|---|---|---|
| `pontos_atendidos` | lista | pontos essenciais da referência que a saída cumpre |
| `pontos_faltantes` | lista | pontos essenciais ausentes, errados ou contraditos |
| `erros_factuais` | lista | afirmações erradas (números, nomes, versões) ou inventadas |
| `nota` | número | 0 a 1: fração dos pontos essenciais cumpridos, descontando erros factuais |
| `aderente` | booleano | cumpre os pontos essenciais sem erro factual relevante |
| `justificativa` | texto | curta, em português |

As duas rubricas:

- **`aderencia`:** a saída atende aos pontos essenciais da referência. Detalhes extras corretos não penalizam.
  Penalizam: ponto essencial ausente, contradição, número ou versão errada, regra inventada e plano aberto para algo que
  a referência diz já existir.
- **`adr`:** a ADR segue o MAN-07: contexto que explica o problema, decisão clara e acionável, pelo menos uma
  alternativa real com o motivo da rejeição, consequências positivas e negativas, coerência com a referência e com o
  código existente citado. Nota 1 = ADR que um time usaria sem retrabalho.

O prompt abre com "Você é o Avaliador da AI Software Factory, um juiz rigoroso e literal", seguido da rubrica, da
demanda, da referência e da saída.

### 1.3 A nota é calculada em código (desde a fase 8)

O modelo enumera os pontos; a **conta** é feita por `conferir_nota`:

```
nota = max(0, (atendidos − erros_factuais) / (atendidos + faltantes))
```

É a definição da própria rubrica ("fração dos pontos essenciais cumpridos, descontando erros factuais"). A nota que o
modelo escreveu fica em `nota_modelo`, para rastreio. Sem nenhum ponto listado, não há o que contar, e vale a nota do
modelo limitada a [0, 1]. A seção 3.5 conta por que isso mudou.

### 1.4 Qual modelo julga

O juiz usa o papel `juiz` de `criar_llm` (`fabrica_agentica/config.py`), configurável à parte dos agentes:
`ANTHROPIC_MODEL_JUIZ` (padrão Claude Sonnet) ou `OLLAMA_MODEL_JUIZ` (padrão, o mesmo `OLLAMA_MODEL`), sempre com
temperatura 0. Sem crédito na API desde a fase 3, **todas as notas medidas vêm do Qwen 2.5 14B local**, o mesmo modelo
do sistema avaliado. É a principal ameaça à validade do juiz (seção 4).

### 1.5 Modo demonstração

Sem chave, o juiz é roteirizado (`_julgamento_demo`): devolve nota 0,5, `aderente: false` e a justificativa
"[modo demonstração] juiz roteirizado: a nota não mede nada; use um modelo real". O encanamento (saída estruturada,
avaliadores, experimento) é testado sem custo, e nenhum número de demonstração vira resultado.

## 2. Como foi implementado

| Peça | Arquivo | O que faz |
|---|---|---|
| Skill `julgar_saida` | [`agentes/avaliador_auditor/agente.py`](../fabrica_agentica/agentes/avaliador_auditor/agente.py) | `JulgamentoSaida`, `RUBRICAS`, `julgar_saida(demanda, referencia, saida, criterio)` e `conferir_nota`. Publicada no Agent Card do Avaliador / Auditor ao lado de `auditar_fidelidade` |
| Avaliadores | [`evals/avaliadores.py`](../evals/avaliadores.py) | `resposta_aderencia_spec` e `passo_qualidade_adr` chamam o juiz e devolvem `{"key", "score", "comment"}` no formato do LangSmith; o comentário leva `aderente=`, a justificativa e o que faltou |
| Dataset e gabarito | [`evals/dataset.py`](../evals/dataset.py) | a `referencia` de cada caso: os pontos essenciais que o juiz confere |
| Execução | [`scripts/avaliar_fabrica.py`](../scripts/avaliar_fabrica.py) | `client.evaluate` (LangSmith) ou `--local`; `--sem-juiz` roda só os heurísticos; `--fila-anotacao N` cria a fila humana |
| Rejulgamento | [`scripts/rejulgar_saidas.py`](../scripts/rejulgar_saidas.py) | reaplica o juiz às saídas gravadas, sem rodar a fábrica de novo |
| Rubrica humana | [`scripts/configurar_revisao_humana.py`](../scripts/configurar_revisao_humana.py) | cria as chaves `aderencia_humana` e `trajetoria_humana` (0 a 1) e grava a rubrica na fila de anotação |
| Calibração | [`scripts/calibrar_juiz.py`](../scripts/calibrar_juiz.py) | compara o juiz (antigo e corrigido) com as notas humanas da fila, no mesmo run |
| Testes | [`tests/test_fase6_avaliacao.py`](../tests/test_fase6_avaliacao.py) | saída estruturada no modo demonstração; nota calculada das listas, com erro factual e sem listas |

**Por que uma skill do Avaliador, e não um agente à parte.** O plano de evolução previa um Avaliador (LLM-as-judge) e o
enunciado exige um auditor (Instruction Fidelity Auditing). As duas tarefas julgam uma saída contra as instruções de
origem; a diferença é o momento (no fluxo, antes do H2, ou offline, nos datasets). Duas skills num agente só evitaram
um agente a mais sem ganho, e o Agent Card mostra as duas
([plano, ajustes](plano-implementacao.md#ajustes-em-relação-ao-plano-de-evolução)).

**Ligação com o LangSmith.** Cada rodada de `avaliar_fabrica.py` vira um experimento ligado ao dataset
`fabrica-demandas`. A nota do juiz entra como feedback `resposta_aderencia_spec` e `passo_qualidade_adr` em cada run,
com o comentário, e a fila `fabrica-revisao-humana` pede, nos mesmos runs, as notas humanas `aderencia_humana` e
`trajetoria_humana` ([registro](registro-langsmith.md)).

## 3. Como foi desenvolvido

### 3.1 Etapa 1: o juiz de corretude

O agente único já tinha um juiz (`corretude`, em `observabilidade/avaliacao.py`), com Claude e saída estruturada
(`Julgamento`: nota, correta, justificativa), além do verificador de coerência lógica. O papel `juiz` de `criar_llm`
vem daí. A estrutura foi reaproveitada; o que mudou na etapa 2 foi o objeto julgado (a saída de vários agentes, não uma
resposta de chat) e as rubricas.

### 3.2 Fase 5: a auditoria de fidelidade

A primeira skill do Avaliador / Auditor foi `auditar_fidelidade`, no fluxo. A decisão que depois se repetiu no juiz
nasceu aqui: **o modelo não tem a última palavra sobre o que dá para conferir em código**. O pós-passo
`conferir_processo` verifica por código as instruções de processo (consenso aprovado, documentação, arquivos declarados
iguais aos do git), e um "fiel" do modelo vira falso se a conferência achar uma crítica descumprida. Foi assim que a
execução real da fase 5 pegou o Gerador declarando 7 arquivos que não existiam.

### 3.3 Fase 6: o juiz offline

Com o dataset de 21 casos, a skill `julgar_saida` entrou para os dois critérios de julgamento. Três decisões:

1. **Rubrica com lista de pontos, não nota direta.** Pedir ao juiz os pontos atendidos e faltantes antes da nota dá uma
   justificativa auditável e casa com a `referencia` do gabarito, escrita como lista de pontos essenciais.
2. **Mesmo modelo do sistema, por falta de alternativa.** Sem crédito na API, o juiz é o Qwen local. Isso foi registrado
   como ameaça à validade desde o primeiro relatório.
3. **Fila de anotação humana** para calibrar o juiz antes de usar a nota dele para decidir. Os 5 casos foram escolhidos
   um por categoria, do experimento principal.

### 3.4 Fase 6: o juiz condescendente

A avaliação mostrou o que se temia: o juiz deu **1,00 à qualidade do ADR em 13 de 13 casos** (e depois 16 de 16 na
fase 7), então a métrica não discrimina. Na aderência, ele discriminava os fracassos grosseiros: o agente único antes da
correção do erro 7 (que perguntava o projeto em 15 de 21 casos) tirou 0,24, e depois da correção, 0,91. Mas não separava
os planos bons dos medianos. A leitura registrada na fase 6 foi "o juiz é condescendente", e a calibração contra as
notas humanas ficou como pré-requisito para usar a nota.

### 3.5 Fase 8: a nota que contradizia o próprio juiz

Ao documentar o juiz, a análise das notas gravadas mostrou dois sinais que a leitura "condescendente" não explicava:

- **Nenhuma nota intermediária.** Em todas as rodadas, as notas de aderência e de ADR eram só 0,0 ou 1,0, embora a
  rubrica peça uma fração.
- **Nota 1,0 com `aderente=False`.** O comentário gravado de cada caso começa com o veredito. Havia 6 casos assim na
  versão da fase 7, 4 na avaliação principal da fase 6 e 10 no agente único depois da correção, e as justificativas
  descreviam falhas reais. Em simples-cancelar-existente, por exemplo: "propõe uma nova implementação da funcionalidade
  de cancelamento... o que contradiz a referência que especifica que a funcionalidade já existe".

**Diagnóstico pela saída bruta.** O juiz foi rodado de novo, com `include_raw=True`, em três desses casos. O Qwen
escrevia `"nota": 1` com `"aderente": false` e, por exemplo, 2 pontos atendidos e 1 faltante. Num rejulgamento, ele
escreveu `"nota": 10.0` (escala de 0 a 10). O código fazia `min(max(nota, 0), 1)`, e as duas coisas viravam 1,0. Só a
nota 0 passava intacta, daí o binário.

É a mesma família dos achados das fases 5 a 7: o modelo afirma um número que a própria evidência dele desmente (o saldo
da sprint sem ferramenta, os arquivos que o Gerador não escreveu, a versão "segura" da python-jose). A correção também
segue o mesmo padrão, **capacidade protegida por conferência em código**: o juiz enumera, o código conta. O teste
`test_nota_do_juiz_sai_das_listas_e_nao_do_numero_do_modelo` usa os números da saída bruta real.

**Rejulgamento.** Como as saídas da fábrica estão gravadas (`relatorio/etapa2/fase6_saidas_*.jsonl`), o juiz corrigido
foi reaplicado a elas sem rodar a fábrica de novo (`scripts/rejulgar_saidas.py`, Qwen 2.5 14B, temperatura 0). Os
experimentos no LangSmith ficam com as notas antigas, como registro do que foi medido na hora.

**Resultado do rejulgamento** (113 julgamentos, 41 minutos; [`relatorio/etapa2/fase8_rejulgamento.json`](../relatorio/etapa2/fase8_rejulgamento.json)):

| Versão | Aderência: antes → depois | ADR: antes → depois | Julgamentos | Nota escrita 10 ou 100 | Nota escrita 1 com `aderente: false` | Notas intermediárias depois |
|---|---|---|---|---|---|---|
| Multiagente, fase 6 | 0,95 → 0,87 (21) | 1,00 → 0,86 (13) | 34 | 25 | 2 | 16 |
| Multiagente, fase 7 | 1,00 → 0,90 (21) | 1,00 → 0,88 (16) | 37 | 23 | 3 | 12 |
| Agente único | 0,90 → 0,67 (21) | não produz | 21 | 17 | 2 | 11 |
| Agente único, antes do erro 7 | 0,24 → 0,23 (21) | não produz | 21 | 4 | 1 | 2 |

"Nota escrita" é o número que o modelo pôs no campo `nota`. Em 69 dos 113 julgamentos ele usou a escala de 0 a 10 ou
de 0 a 100, e antes da correção todos viravam 1,0.

**O que mudou na leitura dos resultados.**

1. **O juiz não era só condescendente; ele era cego para o meio da escala.** Com a nota calculada, apareceram 41 notas
   intermediárias, e o ADR deixou de dar 1,00 em todos os casos (0,86 e 0,88).
2. **A comparação agente único × multiagente mudou de conclusão.** Na fase 6, a aderência dava 0,95 contra 0,91, um
   "empate" que sustentava a leitura de que, no planejamento, o multiagente não pagava o que custava. Com o juiz
   corrigido, são **0,87 (fase 6) e 0,90 (fase 7) contra 0,67**. A diferença não vem principalmente de a referência
   pedir um ADR, que o agente único não produz: só 3 dos 24 pontos faltantes do agente único falam de ADR ou de
   arquitetura. O resto são pontos da demanda que ele deixou de fora (testes para cada regra, estorno parcial, motivo
   obrigatório, escopo errado). Nos casos com mais trabalho de especificação, a diferença é grande: media-estorno 0,0
   contra 1,0, simples-listar-pagador 0,0 contra 0,67, simples-vencimento 0,43 contra 1,0.
3. **O que não mudou:** o agente único antes da correção do erro 7 continua em 0,23. O juiz antigo já pegava os
   fracassos grosseiros; o defeito escondia as diferenças entre saídas razoáveis.

A ressalva da seção 4 continua valendo: o juiz ainda é o mesmo modelo do sistema, e a nova conclusão precisa da
calibração humana (seção 3.6) para ser usada como decisão.

### 3.6 Calibração contra as notas humanas (pendente)

A fila `fabrica-revisao-humana` tem os 5 casos, mas as notas humanas ainda não foram dadas. Quando forem,
`scripts/calibrar_juiz.py` compara, **no mesmo run que a pessoa viu**:

- `aderencia_humana` × o juiz antigo (a nota gravada) e × o juiz corrigido (recalculado sobre as saídas do run);
- `trajetoria_humana` × `trajetoria_agentes` (agentevals).

As medidas são o erro absoluto médio e a concordância no veredito (nota ≥ 0,5). O critério para usar a nota do juiz
como decisão (e não só como indicador) é concordar com a pessoa no veredito em pelo menos 4 dos 5 casos. Abaixo disso,
os caminhos são, nesta ordem: ajustar a rubrica com os desacordos como exemplos; trocar o modelo do juiz por um
diferente do sistema (`OLLAMA_MODEL_JUIZ` ou Claude); e, se nada disso bastar, manter a aderência só como sinal
secundário, atrás dos avaliadores heurísticos. Cinco casos são poucos para calibrar pesos, mas bastam para detectar um
juiz que discorda sistematicamente da pessoa.

## 4. Limitações

- **Juiz igual ao sistema.** O Qwen 2.5 14B julga as saídas que ele mesmo produziu. Viés de autopreferência não foi
  medido; a calibração humana e um juiz de outro modelo são as mitigações previstas.
- **A conta não corrige a enumeração.** `conferir_nota` resolve a contradição entre a nota e as listas, mas não um
  ponto faltante que o juiz deixou de listar. A granularidade dos pontos depende de como a referência foi escrita.
- **Amostra pequena.** 21 casos por sistema; um caso muda a média em cerca de 0,05.
- **ADR:** a rubrica de ADR mistura forma (MAN-07) e conteúdo; o juiz tende a premiar a forma, que o Arquiteto sempre
  cumpre por ter o esquema estruturado.
- **Truncamento:** a saída vai ao juiz com até 12 mil caracteres; nos casos maiores, o fim do texto (auditoria,
  código) pode não ser visto.
