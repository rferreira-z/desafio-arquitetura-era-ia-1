# 0005. Política de fallback: técnico sempre, modelo fraco decidido feature por feature

- Status: aceita
- Data: 2026-12-01
- Nível: solução

## Contexto

Na última instabilidade de um provider, metade do helpdesk parou junto (dor 3). Medido na v1: com `anthropic` em `error_500`, F2 e F3 responderam 500 (três tentativas cada, as do SDK, sem outro destino); com `openai` em `timeout`, a F1 terminou em 504 da borda aos 30 s.

Dois fatos do provider simulado definem a política:

1. Os `large` dos dois providers são **equivalentes**: mesma saída para a mesma entrada. Um fallback técnico entre eles não muda o resultado.
2. Os `mini` são piores, mas não do mesmo jeito em todas as tarefas. Comparação feita com a lógica do próprio provider simulado sobre os 5.000 tickets de `data/tickets.jsonl`, confirmada por chamadas reais ao provider nos dois tamanhos:

| Tarefa | `mini` comparado ao `large` | Exemplo observado |
|---|---|---|
| classify | **idêntico** em 5.000 de 5.000 tickets | mesmo `category`/`priority` |
| topics | **idêntico** em 34 de 34 lotes do mês | mesmos temas e contagens |
| suggest | **diferente em 100%**: ~1.000 caracteres contra ~2.400 (267 contra 606 tokens); mais curto, menos passos, mesmo tom e mesma categoria | começa igual ("Olá! Lamento muito...") e para antes |
| extract | **errado em 30,7%** (1.533 tickets): em 14,3% (717) devolve o número da **nota fiscal** no lugar do pedido; em 19,1% (953) perde o produto | "nota fiscal 530720 ... pedido #605065" vira `#530720` no `mini` e `#605065` no `large` |

A pergunta não é "o gateway consegue fazer fallback para o mini?", é **"uma resposta pior é melhor que nenhuma resposta, para quem consome esta feature?"**.

## Opções consideradas

1. Sem fallback (a v1): queda de provider derruba a feature.
2. Fallback técnico para o `large` do outro provider, e modelo fraco para todas as features.
3. Fallback técnico para todas as features, e modelo fraco só onde a resposta pior ainda serve a quem consome.

## Decisão

Opção 3. O mecanismo mora no **gateway** (`router_settings.fallbacks` em `gateway/config.yaml`): a aplicação pede a capacidade primária e não sabe quem respondeu.

**Fallback técnico, para toda capacidade:** depois de esgotar as tentativas no primário, o gateway tenta o grupo `-alt`, o `large` equivalente no outro provider (ADR 0003). Como a saída é a mesma, o fallback técnico é invisível para quem consome.

**Modelo fraco, por feature** (grupo `-weak`, `gpt-fake-mini`, só depois do `-alt`):

### F1 Classificar ticket: aceita o mini

Quem consome: o cliente esperando a confirmação e o roteamento do ticket. Evidência: o `mini` classifica igual ao `large` em 5.000 de 5.000 tickets. Não há perda mensurável, e a alternativa seria o cliente sem confirmação. **Sem large: 200 com a classificação do mini.**

### F2 Sugerir resposta: aceita o mini

Quem consome: um atendente humano, que lê e edita antes de enviar. Evidência: o `mini` gera um texto mais curto (~1.000 contra ~2.400 caracteres), na mesma categoria e tom, sem informação inventada. É um rascunho pior, e um rascunho pior revisado por uma pessoa é melhor que nenhum rascunho: o atendente continua trabalhando, só escreve mais. **Sem large: 200 em SSE com a sugestão do mini.**

### F3 Relatório de temas: aceita o mini

Quem consome: um painel interno de análise. Evidência: o `mini` devolve os mesmos temas e contagens que o `large` em 34 de 34 lotes do mês, e ainda é mais rápido (~2,7 s contra ~9,8 s por lote) e mais barato. **Sem large: o relatório conclui com o mini (202, depois 303 e 200).**

### F4 Extrair dados do pedido: não aceita o mini, falha explicitamente

Quem consome: uma automação de troca e devolução **sem revisão humana**, em que um campo errado gera uma troca errada (frete, estoque e cliente). Evidência: o `mini` erra 30,7% das extrações, e o erro mais grave (14,3%) é silencioso e plausível: devolve um número de 6 dígitos no formato certo, o da nota fiscal, que passa na validação `#NNNNNN` da aplicação e dispararia a troca do pedido errado. Aqui uma resposta pior é pior que nenhuma. **Sem large: 503 com `"Extração indisponível: nenhum modelo confiável respondeu. Nada foi extraído; tente novamente mais tarde."`**, e o `mini` nunca é chamado (não existe grupo `extract-order-weak`).

## Consequências

- Queda de um provider inteiro não derruba nenhuma feature: as quatro respondem pelo outro provider, com a mesma saída.
- Sem nenhum `large`, F1, F2 e F3 continuam funcionando com qualidade conhecida e medida; F4 para de forma explícita, e a automação precisa tratar o 503 (reprocessar depois ou mandar para revisão humana).
- A escolha do modelo fraco é revista se o `mini` mudar: a evidência desta tabela tem que ser medida de novo antes de mudar a política.
- Cada fallback custa latência: até 3 tentativas no primário com backoff, depois o `-alt`. Medido pela borda: F1 com o primário em 500 responde em ~6 s, e sem nenhum large em ~10,5 s (ADR 0008).

## Evidência

Com os dois `large` em `error_500` (`pytest tests/acceptance -k sem_large`):

| Feature | Resposta | `/admin/calls` |
|---|---|---|
| F1 | 200 `{"category": "product_defect", "priority": "high"}` | 3× `gpt-fake-large` 500, 3× `claude-fake-large` 500, 1× `gpt-fake-mini` 200 |
| F2 | 200 SSE até `event: end` | 3× `claude-fake-large` 500, 3× `gpt-fake-large` 500, 1× `gpt-fake-mini` 200 |
| F3 | 202 → 303 → 200 | lotes em `gpt-fake-mini` 200 depois das falhas nos dois `large` |
| F4 | 503 "Extração indisponível..." | 3× `gpt-fake-large` 500, 3× `claude-fake-large` 500, **nenhum** `mini` |

Com só o primário em `error_500` (`pytest tests/acceptance -k primario_em_500`): até 3 tentativas no primário, seguidas de sucesso no `large` do outro provider.
