# Fase 3: Revisão (MVP) — resultados

Fase 3 do [planejamento](plano-implementacao.md). Critério de aceite do plano de evolução: o laço converge ou escalona corretamente. Com esta fase, a fábrica chega ao MVP: Tech Lead supervisor e 5 especialistas autônomos (Requisitos, Arquiteto, Estimador, Gerador e Revisor) falando por A2A.

## F3.1 Agente Revisor

Código: [`agentes/revisor/agente.py`](../fabrica_agentica/agentes/revisor/agente.py).

- **Ferramentas:** `diff_da_branch`, leitura do workspace, `analisar_lint_workspace` (ruff) e o manual. Ele só lê: não altera código nem roda testes.
- **Saída:** `ParecerRevisao`, com `aprovado`, `achados` (arquivo, linha, severidade bloqueante, importante ou sugestão, regra, descrição e correção sugerida), `criterios_sem_teste` e `confianca`.
- **Lint como fato, não como opinião:** depois da entrega do modelo, o passo determinístico `conferir_lint` roda o ruff e acrescenta cada erro como achado bloqueante. Se o modelo aprovou mas há bloqueante, o parecer vira reprovado e fica marcado `aprovacao_corrigida_pelo_lint`.

## F3.2 Laço de reflexão (Reflexion)

```mermaid
flowchart LR
    G["Gerador<br/>implementar_spec"] --> R{"Revisor<br/>parecer + lint"}
    R -->|aprovado| C["concluir"]
    R -->|"reprovado, iteração menor que 3"| A["Gerador<br/>aplicar_ajustes<br/>(memória: tentativa anterior + crítica)"]
    A --> R
    R -->|"reprovado na 3ª iteração"| H{{"escalar ao humano<br/>aceitar · mais uma iteração · encerrar"}}
    H -->|mais uma| A
    H -->|"aceitar ou encerrar"| C
```

Os papéis do padrão Reflexion são:
- **Ator:** o Gerador.
- **Avaliador:** o Revisor, junto com a análise estática.
- **Memória episódica:** a thread privada do Gerador, onde ficam a tentativa anterior e o parecer recebido na tarefa de ajuste.

O supervisor controla o laço com regras em [`supervisor.py`](../fabrica_agentica/agentes/tech_lead/supervisor.py):
- **Situação da demanda:** `situacao()` calcula, a partir do quadro, quantas iterações houve e se o último código já foi revisado e aprovado.
- **O que pode atuar:** `executavel()` é também o guardrail do Agent Router.
  - O Gerador só volta se o código foi revisado e reprovado, abaixo do limite de iterações.
  - O Revisor só atua com código novo.
  - **Não se conclui com código sem revisão aprovada.** Se o modelo do roteador tentar, a escolha é corrigida, e há teste para isso.
- **Escalonamento:** `precisa_escalar()` dispara o `interrupt()` de escalonamento depois da 3ª reprovação, com os bloqueantes e as opções. "Mais uma iteração" aumenta o limite em 1, e "aceitar" grava a decisão em `aprovacoes`, com o autor `humano`.
- **Escolha da skill:** a skill do Gerador é decidida por regra (`implementar_spec` na 1ª vez e `aplicar_ajustes` depois), e não pelo modelo.

Em modo demo, a 1ª versão do Gerador traz de propósito um import sem uso. O laço fica determinístico:

| Rodada | Parecer do modelo | Lint | Resultado |
|---|---|---|---|
| 1 | aprovado | 2 erros (F401, I001) | reprovado, aprovação corrigida pelo lint |
| 2 | aprovado | 0 | aprovado |

## F3.3 A coordenação muda o resultado?

[`scripts/comparar_revisao.py`](../scripts/comparar_revisao.py) roda 5 demandas reais do PagaFacil pela fábrica, com Claude. Para cada uma, mede lint e testes em dois commits da mesma branch:
- **Sem Revisor:** o commit da 1ª iteração do Gerador, que é o que sairia sem revisão.
- **Com Revisor:** o commit final, depois do laço.

**Situação: execução real interrompida.** Os créditos da API da Anthropic acabaram durante a 2ª demanda (erro 400 "credit balance is too low"), e a 3ª falhou já no `classificar`. Os resultados das duas primeiras estão em [`relatorio/etapa2/fase3_revisao_anthropic_parcial.json`](../relatorio/etapa2/fase3_revisao_anthropic_parcial.json). O script agora grava o resultado a cada demanda e registra a falha de uma sem perder as outras. As 3 demandas restantes rodam com `.venv/bin/python scripts/comparar_revisao.py` quando houver crédito.

| Demanda | Revisões | Sem Revisor (1ª iteração) | Com Revisor (final) |
|---|---|---|---|
| Listar pagamentos de um pagador, com paginação | 3, aprovado na 3ª | lint 0; testes 20 ok, 0 falhando | lint 0; testes 23 ok, **2 falhando** |
| Resumo com total pago e pendente | 1, reprovado (o ajuste falhou por falta de crédito) | lint 0; 22 ok, 0 falhando | igual |

**O que a execução real mostrou**

1. **O laço muda o resultado, mas não necessariamente para melhor.** Na 1ª demanda, as revisões corrigiram defeitos reais:
   - uma função chamada pela rota que não existia (`_auditar`);
   - um trecho final de `main.py` duplicado e quebrado;
   - um import faltando num teste;
   - erros de JWT que viravam 500 em vez de 401, 403 ou 503.

   O Revisor também pediu mais testes, e o Gerador escreveu testes que **ninguém executou**: 2 deles falham. Reflexão sem execução real pode regredir. É o argumento empírico para o QA da fase 4 rodar os testes no sandbox e ter o maior peso no consenso (0,40).
2. **Defeito no protocolo.** Na iteração 2, o Gerador registrou no commit: "O parecer do Revisor não veio com a tarefa".
   - **O que o espião mostrou:** um transporte espião provou que o supervisor entregava o parecer (`entradas.pareceres.revisor`, com os achados). O modelo não o encontrou: o prompt citava a chave como se fosse plana, e o contexto da iteração anterior era longo.
   - **Correção:** os achados agora vão também no texto da instrução, ordenados por severidade (`achados_para_instrucao`), e o Gerador recusa explicitamente uma tarefa `aplicar_ajustes` sem parecer.
   - **Teste de regressão:** `test_ajuste_recebe_os_achados_no_texto_e_recusa_tarefa_sem_parecer`.

   É um caso de falha "na transição entre agentes", como o enunciado prevê no bloco 4.
3. **Custo:** a demanda com 3 revisões levou 422 s, contra cerca de 260 s de uma demanda sem laço na fase 2.

Em modo demo, as 5 demandas mostram o efeito esperado do lint: 10 erros na 1ª iteração e 0 no final, com 5 aprovações do modelo corrigidas pelo lint.

## F3.4 Streaming na interface

- **Página:** [`pages/1_Fabrica_multiagente.py`](../pages/1_Fabrica_multiagente.py) aparece no menu do Streamlit.
- **Eventos:** `Fabrica.transmitir()` junta dois streams do LangGraph e entrega os eventos enquanto o trabalho acontece:
  - `updates` traz os passos do supervisor: triagem, decisão do Agent Router com justificativa e o resultado de cada delegação, incluindo aprovado ou reprovado e bloqueantes.
  - `custom` traz os passos internos de cada especialista: ferramentas chamadas e artefato pronto.
- **Origem dos eventos dos especialistas:** cada nó de delegação repassa os eventos pelo `get_stream_writer()`. No transporte local, eles vêm do `stream("updates")` do subgrafo. No transporte A2A, vêm do `message/stream` (SSE) do Agent Server, remontado numa tarefa final.
- **Pausas:** perguntas de especialistas e escalonamentos aparecem como formulário, e a resposta retoma o grafo com `Command(resume)`.
- **Painéis:** a página mostra as rotas do Agent Router e o quadro (Blackboard), com o histórico de escritas.
- **Teste:** `tests/test_fase3_interface.py` (Streamlit `AppTest`, modo demo) envia uma demanda, confere o fluxo transmitido e responde a uma pergunta de especialista.

## Testes

Todos em modo demonstração e com sandbox falso: 65 passando (32 da etapa 1, 14 da fase 1, 11 da fase 2 e 8 da fase 3).
