# Fase 4: Qualidade em paralelo — resultados

Fase 4 do [planejamento](plano-implementacao.md). Critério de aceite: os três pareceres (Revisor, QA e Segurança) chegam ao Tech Lead no mesmo ciclo, e o consenso decide.

Com esta fase, a fábrica tem o Tech Lead supervisor e 8 especialistas autônomos: Requisitos, Arquiteto, Estimador, Gerador, Revisor, QA, Segurança e Documentação.

> **Execução real pendente.** Os créditos da API da Anthropic acabaram na fase 3. Tudo desta fase foi verificado em modo demonstração, com os portões determinísticos reais (ruff, pytest no sandbox Docker, bandit, varredura de segredos e OSV). A execução com Claude fica para quando houver crédito.

## Fluxo

```mermaid
flowchart TD
    G["Gerador"] --> R{{"Agent Router: qualidade"}}
    R --> F["despachar_qualidade<br/>fan-out com Send"]
    F --> RV["Revisor<br/>parecer + ruff"] & QA["QA<br/>testes no sandbox"] & SG["Segurança<br/>bandit, segredos, OSV"]
    RV & QA & SG --> C{"consenso<br/>fan-in"}
    C -->|aprovar| D["Documentação<br/>README, CHANGELOG, texto do PR"]
    C -->|"ajustar, iteração menor que 3"| G
    C -->|"indeciso, ou ajustar na 3ª"| H{{"escalar ao humano"}}
    D --> FIM["concluir"]
```

- **Fan-out:** `despachar_qualidade` devolve `Command(goto=[Send(...)])` para os três nós de delegação. Eles rodam no mesmo superstep, sobre o mesmo commit.
- **Ramos paralelos:** só escrevem chaves com reducer (o quadro, cada um na própria seção, e `messages`) e todos seguem para `consenso`. O LangGraph agenda o `consenso` uma única vez, com os três pareceres.
- **Pelo A2A:** o mesmo fluxo foi verificado com os especialistas no Agent Server. No custo da demanda, revisor, qa e seguranca aparecem com transporte `a2a`, duas vezes (uma por rodada), seguidos da documentacao.

## F4.1 QA / Testes

Código: [`agentes/qa/agente.py`](../fabrica_agentica/agentes/qa/agente.py) e [`sandbox/executor.py`](../fabrica_agentica/sandbox/executor.py).

- **O que faz:** escreve testes para critérios sem cobertura numa pasta privada (`workspaces/<demanda>__qa`), fora da branch, porque o Gerador é o único que escreve código nela. Depois executa a suíte do serviço junto com esses testes.
- **Sandbox Docker:** roda em duas etapas.
  1. As dependências do `pyproject` são instaladas num volume (`pip --target`), com rede, só para isso, e ficam em cache por conjunto de dependências.
  2. Os testes rodam em `python:3.12-slim` com `--network none`, 1 GB, 1 CPU, `--pids-limit 256`, sistema de arquivos só para leitura, código montado só para leitura e timeout de 120 s.
- **Evidência do isolamento:** o teste `test_sandbox_docker_sem_rede` (rode com `FABRICA_TESTAR_DOCKER=1`) tenta abrir conexão com o PyPI de dentro do container e falha, como deve. O código real da demanda 1 da fase 3, rodado no sandbox, reproduziu exatamente os 23 testes passando e os 2 falhando.
- **Sem Docker:** o modo local monta um ambiente efêmero com `uv` e as dependências do serviço, e o relatório registra `isolamento: processo local`.
- **Passo determinístico:** `executar_e_conferir` reexecuta os testes depois do parecer do modelo. Falha na suíte do projeto é fato objetivo. Falha só nos testes extras do QA entra como voto do QA, com a causa provável que ele apontou.

## F4.2 Segurança

Código: [`agentes/seguranca/agente.py`](../fabrica_agentica/agentes/seguranca/agente.py) e [`ferramentas/qualidade.py`](../fabrica_agentica/ferramentas/qualidade.py).

- **O que verifica:** SAST com `bandit`, segredos nas linhas acrescentadas pela branch (chaves AWS, GitHub, Anthropic, OpenAI, chave privada e senha literal) e dependências do `pyproject` contra a base OSV, com a regra de CVSS do MAN-04.
- **Veto:** segredo exposto, CVSS ≥ 7,0 ou achado do bandit de severidade e confiança altas. O veto reprova, qualquer que seja o placar.
- **Falha fechada:** se a Segurança, ou o Revisor, não conseguir rodar a verificação determinística, o parecer reprova com um achado explícito. Essa regra nasceu de um defeito real, descrito abaixo.

## F4.3 e F4.4 Consenso ponderado

Código: [`grafo/consenso.py`](../fabrica_agentica/grafo/consenso.py). A decisão tem duas camadas:

1. **Portões objetivos (não votáveis):** erro de lint (MAN-02), suíte que não executou ou com teste falhando, e veto da Segurança. Qualquer um deles manda ajustar.
2. **Votação ponderada:** `placar = Σ peso × confiança × voto`, com QA 0,40, Revisor 0,35 e Segurança 0,25. O resultado é:
   - **aprovar** com placar ≥ +0,20;
   - **ajustar** com placar ≤ −0,20;
   - **indeciso** entre esses valores, ou com um parecer ausente, e então a decisão vai para o humano.

**Por que duas camadas:** a votação só deve decidir o que é julgamento. Na rodada 1 da execução demo, o placar dava +0,35 (o QA aprovou com os testes passando e a Segurança também aprovou), mas o lint tinha 2 erros. O portão manda ajustar, porque o MAN-02 não é negociável por maioria.

| Situação (testes) | Resultado |
|---|---|
| Todos aprovam (confianças 0,9, 0,8 e 0,8) | aprovar, placar 0,84 |
| Revisor reprova com confiança 1,0; QA 0,6 e Segurança 0,4 aprovam | indeciso (placar −0,01: 0,24 − 0,35 + 0,10), escala à pessoa com os votos |
| Maioria reprova | ajustar |
| Lint, teste da suíte falhando ou segredo, com votos favoráveis | ajustar, pelo portão objetivo |
| Um parecer ausente | indeciso |

**Escalonamento:** a pessoa vê o placar, a contribuição de cada voto e os portões. Ela pode aceitar, conceder mais uma iteração ou encerrar.

## F4.5 Documentação

Código: [`agentes/documentacao/agente.py`](../fabrica_agentica/agentes/documentacao/agente.py).
- **Quando atua:** só depois do consenso "aprovar". O Agent Router não deixa concluir com código aprovado e não documentado.
- **O que escreve:** README e CHANGELOG do serviço, só arquivos `.md`, mais o título e a descrição do PR, num commit próprio com autoria "Documentação (AI Software Factory)".

## Defeito encontrado nesta fase

O teste do veto mostrou que uma chave AWS plantada no código **não** era detectada. A causa estava no contrato de leitura da Segurança (`LEITURAS`), que só incluía a seção `codigo`. Sem o projeto, o passo determinístico não achava a pasta e pulava as verificações em silêncio, e o parecer aprovava.

Correções:
- **Contrato:** a Segurança passou a ler também a `demanda`.
- **Fallback:** `pasta_da_tarefa` deduz a pasta pelos arquivos alterados.
- **Falha fechada:** Revisor e Segurança reprovam quando não conseguem verificar.
- **Teste:** `test_seguranca_e_revisor_falham_fechado_sem_projeto`.

É o mesmo tipo de falha "na transição entre agentes" da fase 3: cada agente funcionava sozinho, e o defeito estava no contrato entre eles.

## Testes

São 71 passando e 1 opcional (sandbox Docker), em modo demonstração:
- 32 da etapa 1;
- 14 da fase 1;
- 11 da fase 2;
- 8 da fase 3;
- 6 da fase 4.
