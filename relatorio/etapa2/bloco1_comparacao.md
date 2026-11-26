# Bloco 1: comparação das arquiteturas (provedor: anthropic)

| Arquitetura | Corretas | Latência média (s) | Chamadas ao modelo | Ferramentas | Tokens médios |
|---|---|---|---|---|---|
| react | 10/10 | 10.1 | 2.7 | 3.6 | 18500 |
| react_primeira_fixa | 2/2 | 23.4 | 5.0 | 8.0 | 38610 |
| plan_execute | 10/10 | 44.5 | 10.4 | 5.9 | 55412 |

Só as 2 demandas de planejamento:

| Arquitetura | Corretas | Latência média (s) | Chamadas ao modelo | Ferramentas | Tokens médios |
|---|---|---|---|---|---|
| react | 2/2 | 27.1 | 5.0 | 11.0 | 42526 |
| react_primeira_fixa | 2/2 | 23.4 | 5.0 | 8.0 | 38610 |
| plan_execute | 2/2 | 113.4 | 21.0 | 18.0 | 141389 |
