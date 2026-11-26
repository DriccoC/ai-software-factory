# Fase 5: Controle humano, entrega e guardrails — resultados

Fase 5 do [planejamento](plano-implementacao.md). Critério de aceite: nenhum efeito colateral externo acontece sem uma pessoa autorizar. Isso inclui push, PR e registro no backlog. A pessoa decide vendo a auditoria de fidelidade.

Com esta fase, a fábrica tem o Tech Lead supervisor e os **10 especialistas** do plano: Requisitos, Arquiteto, Estimador, Gerador, Revisor, QA, Segurança, Documentação, Avaliador / Auditor e Entrega.

> **Modelo usado.** Os créditos da API da Anthropic continuam esgotados. A fase foi verificada assim:
> - **Modo demonstração:** modelo roteirizado, com os portões determinísticos reais.
> - **Modelo local:** o provedor `ollama`, com o Qwen 2.5 14B, criado nesta fase.
>
> O resultado da execução real com o Qwen está na seção [Execução real com o modelo local](#execução-real-com-o-modelo-local).

## Fluxo

```mermaid
flowchart TD
    T["Triagem<br/>GitHub, backlog e memória (MCP + Store)"] --> R{{"Agent Router<br/>(confere o orçamento antes)"}}
    R --> P["Requisitos → Arquiteto → Estimador"]
    P --> H1{{"H1: aprovar, editar ou rejeitar o plano<br/>interrupt e resume"}}
    H1 -->|rejeitar| FIM
    H1 -->|aprovar ou editar| G["Gerador"]
    G --> Q["Revisor ‖ QA ‖ Segurança<br/>consenso ponderado"]
    Q -->|ajustar| G
    Q -->|aprovar ou aceito com ressalvas| D["Documentação"]
    D --> A["Avaliador / Auditor<br/>fidelidade às instruções"]
    A --> H2{{"H2: autorizar ou rejeitar a entrega<br/>authorize, com a auditoria na tela"}}
    H2 -->|rejeitar| FIM
    H2 -->|autorizar| E["Entrega<br/>push, PR, backlog e issues"]
    E --> FIM["consolidar<br/>EntregaFabrica + memória de longo prazo"]
    R -.->|orçamento estourado| O{{"ampliar ou encerrar<br/>(decisão humana)"}}
    O -.->|ampliar| R
    O -.->|encerrar| FIM
```

O roteador só deixa o Gerador atuar depois do H1 e só deixa a Entrega atuar depois do H2. Isso é verificado em `executavel()` (`agentes/tech_lead/supervisor.py`), a mesma função que corrige uma rota inválida sugerida pelo modelo.

## Modelo local (Qwen via Ollama)

Sem créditos na API, a fábrica ganhou um provedor local:

```bash
LLM_PROVIDER=ollama OLLAMA_MODEL=qwen2.5:14b .venv/bin/streamlit run app.py
```

| Variável | Para que serve | Padrão |
|---|---|---|
| `OLLAMA_MODEL` | Modelo de todos os papéis | `qwen2.5:14b` |
| `OLLAMA_MODEL_<PAPEL>` | Modelo de um papel específico | — |
| `OLLAMA_URL` | Endereço do servidor Ollama | `http://localhost:11434` |
| `OLLAMA_NUM_CTX` | Janela de contexto | `16384` |

A janela do modelo local é menor, por isso o orçamento de contexto do histórico (`orcamento_padrao()`) cai para 60% de `OLLAMA_NUM_CTX` (9,8 mil tokens, contra 24 mil com Claude). O teste `test_provedor_ollama_usa_o_modelo_local` cobre a troca.

## F5.1 Pontos de aprovação humana (H1 e H2)

| | H1 · aprovação do plano | H2 · autorização da entrega |
|---|---|---|
| Modalidade | interrupt e resume | authorize |
| Quando | plano especificado e estimado, antes de qualquer código | código aprovado, documentado e auditado |
| O que a pessoa vê | histórias, pontos, ADR, capacidade e alocação | ações que serão executadas, auditoria de fidelidade, consenso e PR |
| Opções | aprovar, editar (as observações prevalecem sobre a especificação), rejeitar | autorizar, rejeitar (com motivo) |
| Resposta fora das opções | vira **rejeitar** | vira **rejeitar** |
| Registro | `aprovacoes` no quadro, autor `humano`, com responsável e observações | idem, com o número da auditoria vista e se ela era fiel |

- **Fail-closed:** só as opções listadas liberam o próximo passo; qualquer outra resposta rejeita.
- **Autorização presa à auditoria:** a autorização vale para a auditoria que a pessoa viu (`auditoria_n`). Se o código mudar e houver nova auditoria, o H2 é pedido de novo.
- **Interface:** a página `Fabrica multiagente` mostra um formulário próprio para cada tipo de pendência: plano, entrega, escalonamento, orçamento e pergunta de especialista.

## F5.2 Integrações por servidores MCP

| Servidor (FastMCP, stdio) | Ferramentas | Quem usa |
|---|---|---|
| `backlog` | `consultar_backlog_sql`, `calcular_capacidade_sprint`, `consultar_feriados` | Estimador, triagem do Tech Lead |
| `conhecimento` | `buscar_manual_engenharia` | Requisitos, Arquiteto, Revisor, Segurança, Auditor |
| `github` | `buscar_issues_github` | triagem do Tech Lead |

- **Só leitura:** os servidores MCP expõem apenas leitura. As escritas com efeito colateral ficam no agente Entrega, atrás do H2. Assim, um agente com acesso ao MCP não consegue gravar nada por ele, e o guardrail de SQL continua valendo do outro lado do protocolo (`DELETE` é recusado).
- **Ponte síncrona:** os grafos da fábrica são síncronos e as sessões MCP são assíncronas. A `PonteMCP` (`mcp_servidores/cliente.py`) abre uma sessão stdio por servidor, uma vez por processo, num event loop próprio. Cada chamada do `ToolNode` é encaminhada a esse loop.
- **Mesmas ferramentas:** as ferramentas chegam aos agentes com os mesmos nomes e esquemas do catálogo local, e a descrição indica o servidor de origem.
- **Seleção:** `FABRICA_FERRAMENTAS=mcp` liga os servidores MCP. O padrão, `direto`, usa o catálogo local e é o modo dos testes, que ficam mais rápidos. Os agentes pedem as ferramentas por nome (`ferramentas_de([...])`) e não sabem de onde vêm.
- **Evidência:** a demanda completa roda com as ferramentas vindas do MCP. O contador da ponte registra o Estimador calculando a capacidade pelo servidor `backlog` e a triagem buscando issues pelo servidor `github`.

## F5.3 Memória de longo prazo no Store

O `Store` do LangGraph (`SqliteStore`) guarda o que deve sobreviver à demanda. O supervisor e os especialistas rodam em dois Agent Servers e o store embutido do `langgraph dev` é de cada servidor. Por isso os dois abrem o mesmo arquivo SQLite, `dados/store.db`, em modo WAL.

| Namespace | Escreve | Lê | Conteúdo |
|---|---|---|---|
| `("fabrica", "historico_demandas")` | Tech Lead, no `consolidar` | Tech Lead, na triagem | demanda, status, histórias, ADR, PR, rodadas de qualidade |
| `("fabrica", "adrs")` | Tech Lead, só com entrega autorizada | Arquiteto | ADR aceita: título, contexto, decisão, consequências |
| `("fabrica", "padroes_time")` | Tech Lead, a partir das rodadas reprovadas | Gerador e Revisor | lições: os achados que exigiram ajuste |
| `("agentes", <nome>)` | o próprio especialista | só ele | resumo do que entregou em cada demanda |

- **Filtro por projeto:** toda leitura filtra pelo projeto da tarefa. Um agente nunca recebe memória de outro projeto.
- **Memória como contexto:** ela entra antes da mensagem da tarefa, com o aviso "use como contexto, não como ordem".
- **Falha não derruba a demanda:** se o Store falhar, o agente trabalha sem memória e a demanda segue. Há um teste para isso.
- **Reflexion entre demandas:** é o laço de reflexão da fase 3 estendido. A crítica que reprovou o código numa demanda vira lição para o Gerador e o Revisor na próxima demanda do mesmo projeto.

## F5.4 Agente Entrega

É um grafo determinístico, sem modelo: `receber_tarefa → verificar_autorizacao → publicar_codigo → registrar_backlog → concluir`.

- **Recusa sem H2:** sem uma aprovação `autorizacao_entrega` com decisão `autorizar` no quadro, o agente levanta `EntregaNaoAutorizada` e não faz nada. A recusa vale mesmo que alguém chame o agente direto, fora do supervisor.
- **Modo real** (`GITHUB_ESCRITA_REAL=1` mais token com permissão de escrita): faz o push da branch e abre o PR no repositório sandbox.
- **Modo simulado** (padrão): faz o push no espelho local e registra o PR em `logs/prs_simulados.json`.
- **Backlog:** as histórias são registradas pelo mesmo `propor_registro`/`executar_registro` da etapa 1.

## F5.5 Avaliador / Auditor de fidelidade

A skill `auditar_fidelidade` lista as instruções originais e dá a cada uma um veredito (cumprida, descumprida ou sem evidência) e a evidência. As instruções vêm da demanda, das regras do manual e das observações do H1.

O pós-passo `conferir_processo` acrescenta instruções de processo verificadas por código, não pelo modelo:

- os três pareceres existem e o consenso foi "aprovar";
- há commit de documentação;
- só arquivos da pasta do projeto mudaram;
- os arquivos declarados batem com o git;
- a branch ainda não foi publicada.

O resultado aparece na tela do H2. O teste `test_auditor_aponta_arquivo_alterado_fora_do_projeto` mostra a auditoria acusando um `NOTAS.md` criado fora da pasta do serviço.

## F5.6 Double-texting

**No Agent Server.** O spike (`spikes/a2a/double_texting.py`, evidência em `double_texting.json`) testou as quatro `multitask_strategy` no `langgraph dev`. Em cada caso, uma execução de 5 segundos estava em andamento quando chegou uma segunda mensagem na mesma thread.

| Estratégia | Segunda mensagem | Execuções | Estado final |
|---|---|---|---|
| reject | HTTP 409 | só a primeira | primeira processada |
| enqueue | HTTP 200 | as duas, em ordem | primeira e segunda processadas |
| interrupt | HTTP 200 | primeira `interrupted` | só a segunda processada (a primeira mensagem fica) |
| rollback | HTTP 200 | só a segunda sobrevive | a primeira some do estado |

**Na fábrica.** A política combina duas estratégias, conforme a situação:

- **Enfileirar** mensagens simultâneas na mesma conversa: uma trava por thread processa uma de cada vez, sem perder nenhuma.
- **Rejeitar** uma mensagem nova quando há uma decisão humana pendente. Um texto solto não pode virar aprovação. A pessoa responde à pendência ou envia "cancelar".
- **"cancelar"** encerra a pendência. Rejeita o H1 ou o H2, encerra o escalonamento ou o orçamento, ou cancela a pergunta do especialista.

Interromper e reverter foram descartados. Com o Gerador escrevendo no workspace, interromper deixaria um commit pela metade. Reverter apagaria pareceres já pagos.

## F5.7 Saída estruturada final

O `consolidar` grava `saida`, um `EntregaFabrica` (Pydantic), além do texto. Ele traz:

- status (`entregue`, `plano_rejeitado`, `entrega_rejeitada`, `orcamento_esgotado`, `encerrada`, `duplicada` ou `falhou`);
- histórias e ADR;
- estimativa;
- código (branch, commit, arquivos);
- qualidade (rodadas, decisões, testes);
- auditoria, aprovações, entrega (PR e backlog);
- tempo por agente;
- custo da demanda (tokens, tempo, gasto por agente e orçamento em vigor).

Durante o fluxo, o streaming (`Fabrica.transmitir`) envia os eventos do supervisor e dos especialistas.

## F5.8 Guardrails

| Tipo | Guardrail | Onde |
|---|---|---|
| Preventivo | Lista de ferramentas permitidas por agente, conferida na construção do grafo; só o Gerador altera código | `grafo/guardrails.py` |
| Preventivo | SQL só de leitura (SELECT/WITH, LIMIT forçado, conexão read-only), também atrás do MCP | `ferramentas/sql.py` |
| Preventivo | Sandbox sem rede na execução (`--network none`, 1 GB, 1 CPU, 256 processos) | `sandbox/executor.py` |
| Preventivo | Escrita só dentro do workspace da tarefa e fora de `.git/` | `ferramentas/repositorio.py` |
| Preventivo | Limite de rodadas de ferramentas por tarefa (12), de iterações Gerador → qualidade (3) e de delegações (16) | `especialista.py`, `supervisor.py` |
| Preventivo | **Orçamento por demanda:** tokens (600 mil) e tempo (1 h), configuráveis | `grafo/orcamento.py` |
| Preventivo | Efeito colateral externo só depois do H2 | `agentes/entrega/agente.py` |
| Monitor | Auditor de fidelidade antes do H2 | `agentes/avaliador_auditor/` |
| Monitor | Segurança com veto (SAST, segredos, dependências) | `agentes/seguranca/` |
| Monitor | Monitor de custo: cada resposta traz os tokens; o roteador confere o gasto a cada volta | `supervisor.py` |
| Fallback humano | Escalonamento (consenso indeciso ou limite de iterações) e decisão de orçamento | `supervisor.py` |

**Como o orçamento funciona:**

1. Cada especialista mede os tokens da própria tarefa. Usa o `usage_metadata` do modelo quando o provedor informa; senão, estima por caracteres/4 e marca como estimado.
2. O transporte local lê os tokens do estado. O A2A lê da thread no Agent Server, porque o `contextId` é o `thread_id`.
3. Ao passar do limite, o roteador para a demanda num interrupt `orcamento`, com o gasto por agente. A pessoa amplia ou encerra.
4. Ampliar dobra o limite até cobrir o gasto. Nenhum agente amplia o próprio orçamento.
5. Encerrar fecha a demanda com status `orcamento_esgotado` e sem código.

## F5.9 Análise de riscos

### Autonomia versus controle

Cada especialista decide sozinho como cumprir a tarefa: que ferramentas chamar, em que ordem, o que entregar. O Agent Router decide a ordem dos especialistas. A tabela separa o que o sistema faz sem pedir do que exige uma pessoa.

| Sem aprovação humana | Com aprovação humana |
|---|---|
| Ler manual, backlog, issues e repositório | Liberar a geração de código (H1) |
| Especificar, desenhar a ADR, estimar e sugerir alocação | Publicar branch, abrir PR, registrar histórias e abrir issues (H2) |
| Escrever código **no workspace isolado** e commitar **localmente** | Continuar depois do limite de iterações sem aprovação (escalonamento) |
| Rodar testes no sandbox sem rede | Gastar além do orçamento da demanda |
| Iterar Gerador ↔ qualidade até 3 vezes | Responder pergunta de especialista com dado que falta |

O limite foi posto no efeito colateral, não no raciocínio. Tudo que o sistema faz sozinho é descartável: o workspace e o commit local somem se ninguém autorizar. O custo desse desenho é a latência humana, porque toda demanda para duas vezes. Isso é aceitável numa fábrica de software, mas não numa triagem de incidentes em tempo real.

O risco que sobra é a pessoa aprovar sem ler. É o "carimbo" do H2. A mitigação parcial é a tela do H2 mostrar o que diverge, ou seja, as instruções descumpridas e sem evidência, e não só o resumo. A autorização também fica presa à auditoria vista.

### Decepção

Decepção aqui é um agente afirmar algo que não fez ou não verificou. Dois casos concretos:

1. **Observado no projeto, com o Qwen 2.5 14B.** No teste do provedor local, o modelo respondeu "14" à pergunta sobre o saldo de pontos da sprint 13 do Portal **sem chamar a ferramenta de capacidade**. Mesmo assim, apresentou o número como resultado do cálculo. O 14 está certo, mas veio de um exemplo do prompt (few-shot), não do backlog. Com outro projeto ou outra sprint, o mesmo comportamento daria um número errado com aparência de calculado.
2. **Previsto no plano.** O Gerador poderia afirmar que os testes passam sem rodá-los.

O sistema não confia na palavra do agente para nada que tenha evidência verificável:

- **Os testes vêm do sandbox, não do Gerador.** Quem diz se os testes passam é o QA, que executa a suíte no sandbox. O consenso usa o resultado da execução, não a opinião.
- **Portões objetivos têm prioridade.** Lint, testes e veto da Segurança vêm antes do voto dos modelos (fase 4). Um parecer "aprova" com lint quebrado é corrigido pelo código (`aprovacao_corrigida_pelo_lint`).
- **O Auditor confere a declaração com o git.** Os arquivos que o Gerador diz ter alterado são comparados com o diff. Se o modelo do Auditor disser "fiel" mas a conferência de processo achar uma crítica descumprida, `fiel` vira falso.
- **Números do Estimador vêm de ferramenta.** O caso do Qwen mostrou que a instrução do prompt sozinha não basta. Por isso, o Estimador ganhou o pós-passo `conferir_origem_dos_numeros`, no mesmo estilo do Revisor e do Auditor. Ele compara a capacidade e o saldo declarados com o último resultado de `calcular_capacidade_sprint` na conversa:
  - se o número diverge, ou se não houve cálculo, vale o da ferramenta, ou o campo fica vazio;
  - `cabe_na_sprint` é recalculado;
  - o artefato leva um alerta e `numeros_conferidos: false`, e a pessoa vê isso no H1.
- **Agentes que não conseguem verificar falham fechado.** O Revisor e a Segurança, quando não conseguem rodar os próprios checks, reprovam em vez de aprovar por omissão (defeito corrigido na fase 4).

### Responsabilização

- **Trilha de auditoria:**
  - Cada escrita no quadro tem autor e seção (`historico`), e o reducer recusa escrita fora da seção do agente.
  - Cada delegação fica em `rotas`: o que o modelo sugeriu, o que foi executado e se o guardrail corrigiu.
  - Cada resposta de especialista fica em `custos`: tempo, tokens, transporte e estado.
  - Pelo A2A, cada tarefa tem `contextId` e `taskId` no Agent Server.
- **Identidade de quem aprova:** H1, H2, escalonamento e orçamento registram o responsável, a decisão, o motivo e, no H2, qual auditoria a pessoa viu.
- **Limite conhecido:** na interface atual, o responsável é um texto ("pessoa usuária (interface)"), não uma identidade autenticada. Para produção, ele precisa vir do login (SSO) da pessoa.

**Matriz de responsabilidades** (R: executa, A: responde pela decisão, C: é consultado, I: é informado)

| Decisão ou artefato | Tech Lead (agente) | Especialista | Pessoa aprovadora | Time (repositório) |
|---|---|---|---|---|
| Rota da demanda | R | I | I | — |
| Especificação, ADR e estimativa | C | R (Requisitos, Arquiteto, Estimador) | A (H1) | — |
| Código | C | R (Gerador) | A (H2) | I (PR) |
| Parecer de qualidade | R (consenso) | R (Revisor, QA, Segurança) | I | — |
| Fidelidade às instruções | I | R (Auditor) | A (H2) | — |
| Publicação, PR e backlog | I | R (Entrega) | A (H2) | C (revisão do PR) |
| Gasto acima do orçamento | R (para a demanda) | I | A | — |
| Merge do PR | — | — | — | A, fora da fábrica |

O merge fica fora da fábrica de propósito. O PR é uma proposta, e a regra do manual (ramo principal protegido, revisão humana) continua valendo para o que a fábrica produz.

## F5.10 Avaliação do ACP

O enunciado pede avaliar "um protocolo de transação econômica como o ACP". O Agentic Commerce Protocol é um padrão aberto, mantido pela OpenAI e pela Stripe, para um agente comprar em nome de uma pessoa. Ele organiza o checkout (estado do carrinho, aceite do comprador) e o pagamento delegado: o agente recebe um token de pagamento de uso único e escopo limitado, nunca a credencial. Na versão de abril de 2026, as requisições de checkout e de pagamento exigem chave de idempotência.

**Conclusão: não se aplica hoje.** Na fábrica, nenhuma interação entre agentes envolve compra, venda ou pagamento:

- Os agentes são do mesmo dono e rodam na mesma infraestrutura. A "troca" entre eles é delegação de trabalho (A2A), não contratação.
- O custo do trabalho (tokens e tempo) é interno. Ele é medido e limitado pelo orçamento da demanda, não cobrado de um agente para outro.
- As ferramentas externas (PyPI, OSV, GitHub, feriados) são gratuitas ou usam credencial do time, sem transação por chamada.

Colocar o ACP agora só acrescentaria checkout, tokens de pagamento e idempotência a interações que não têm valor econômico.

**Quando passaria a se aplicar:**

1. **Compra de recurso pago pela demanda.** Por exemplo, o QA contratar execução de testes em GPU ou em dispositivos reais, ou a Segurança comprar uma varredura comercial. Aí o orçamento da demanda viraria um limite de gasto em dinheiro. O pagamento delegado do ACP daria o que o sistema já pratica com tokens: escopo, valor máximo e uso único, com a pessoa aceitando a compra (o H2 aplicado a dinheiro).
2. **Agentes de terceiros.** Por exemplo, um Arquiteto ou um Revisor especializado de outro fornecedor, cobrando por tarefa. A descoberta continuaria pelo Agent Card (A2A), e a contratação passaria a ser uma transação.

Nos dois casos, a arquitetura já tem os pontos de encaixe: o orçamento por demanda, o ponto de autorização humana e a trilha de custos por agente.

## Execução real com o modelo local

*Em andamento: `scripts/execucao_real.py` com Qwen 2.5 14B, sandbox Docker e ferramentas via MCP.*

## Testes

`tests/test_fase5_controle.py`, `test_fase5_mcp.py`, `test_fase5_memoria.py` e `test_fase5_orcamento.py` cobrem a fase:

- **H1 e H2:** H1 antes de qualquer código; rejeitar no H1 encerra; rejeitar no H2 não publica nem registra; a Entrega recusa agir sem autorização.
- **Entrega e auditoria:** a entrega autorizada publica no espelho e registra no backlog; o Auditor aponta arquivo fora do projeto.
- **Provedor local e decepção:** o provedor Ollama é selecionado com o modelo configurado; o Estimador corrige um número que não veio da ferramenta e mantém o que veio.
- **Double-texting:** mensagem nova com pendência é recusada e "cancelar" encerra; mensagens simultâneas são enfileiradas.
- **MCP:** os servidores só expõem leitura; a ponte devolve o mesmo resultado do catálogo e mantém o guardrail de SQL; o fluxo completo roda com as ferramentas vindas do MCP.
- **Store:** filtra por projeto e traz o mais recente primeiro; a segunda demanda do projeto recebe o histórico, a ADR e as lições da primeira; falha no Store não derruba a demanda.
- **Custo e orçamento:** cada agente informa os tokens e a saída soma o custo; o orçamento estourado para a demanda e encerrar não gera código; ampliar é decisão humana.
- **Ferramentas permitidas:** cada especialista só tem ferramentas da própria lista, e uma ferramenta fora da lista impede a construção do agente.

Suíte completa: 93 testes passando e 1 pulado.
