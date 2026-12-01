# 0001. Aceitar OpenAI e Anthropic só atrás do gateway, com teto mensal de gasto com IA

- Status: aceita
- Data: 2026-12-01
- Nível: corporativa

## Contexto

O helpdesk usa IA em quatro pontos do atendimento. Na v1, cada feature escolheu o seu provider "porque funcionou melhor no teste" e falava direto com ele, com as chaves na configuração da aplicação. Três fatos pesaram:

- **Dependência de um provider só por feature.** Na instabilidade de um provider, metade do helpdesk parou junto (Diagnóstico da v1, dor 3: com `anthropic` em `error_500`, F2 e F3 responderam 500; com `openai` em `timeout`, F1 terminou em 504 da borda).
- **Gasto sem dono e sem teto.** O relatório do mês que morre no proxy continua rodando e gastando: 34 chamadas, 222.114 tokens de entrada e 12.162 de saída, cerca de US$ 0,85, por um resultado que ninguém recebe (dor 1). Nada na v1 limita ou mostra esse gasto.
- **Os modelos `large` dos dois providers são equivalentes** (mesma saída para a mesma entrada), então ter dois providers aprovados permite redundância real, não só no papel.

Conta do gasto esperado por mês, com os preços do `provider-fake/README.md` e o volume de agosto (5.000 tickets):

| Uso | Custo unitário medido | Volume/mês | Custo/mês |
|---|---|---|---|
| F1 classificar (gpt-fake-large, ~19 tokens de entrada e ~12 de saída) | ~US$ 0,00017 | 5.000 | ~US$ 0,85 |
| F4 extrair (gpt-fake-large, mesma ordem de grandeza) | ~US$ 0,00017 | 5.000 | ~US$ 0,85 |
| F2 sugerir (claude-fake-large, ~606 tokens de saída) | ~US$ 0,0092 | 5.000 | ~US$ 46 |
| F3 relatório do mês (claude-fake-large, 34 lotes) | ~US$ 0,85 | ~4 | ~US$ 3,40 |
| **Total esperado** | | | **~US$ 51** |

## Opções consideradas

1. Deixar cada time escolher provider e gerenciar as próprias chaves (a situação da v1).
2. Padronizar um único provider para toda a empresa.
3. Aprovar dois providers (OpenAI e Anthropic), acessíveis só pelo AI Gateway corporativo self-hosted, com teto mensal de gasto por aplicação aplicado no gateway.

## Decisão

Opção 3. A empresa aceita **OpenAI e Anthropic** como providers de LLM, e nenhuma aplicação fala com eles diretamente: o acesso é sempre pelo AI Gateway (ADR 0002), que é o único lugar com as chaves dos providers. Cada aplicação tem uma chave virtual própria com **teto mensal de gasto**. Para o helpdesk, o teto é **US$ 100 por 30 dias**, cerca de 2× o gasto esperado de ~US$ 51, para absorver picos sem deixar o gasto sem limite.

A opção 2 foi descartada porque um único provider repete a dor 3 em escala de empresa. A opção 1 é o problema que estamos resolvendo.

## Consequências

- Uma queda de provider deixa de derrubar features: toda capacidade tem destino equivalente no outro provider (ADR 0005).
- O gasto com IA passa a ter dono, teto e registro num lugar só (o banco do gateway).
- Passa a ser necessário operar o gateway como peça crítica: se ele cair, toda a IA do helpdesk cai junto. É um ponto único de falha consciente, que troca N integrações frágeis por uma peça vigiada.
- Incluir um terceiro provider é decisão corporativa, revista neste ADR, e tecnicamente só configuração no gateway.

## Evidência

- `gateway/keys.json`: chave `helpdesk-app` com `max_budget: 100` e `budget_duration: "30d"`.
- `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retorna nada e `docker compose exec app env` não mostra as chaves dos providers.
- `curl -s "localhost:4000/key/info?key=sk-helpdesk-app-0001" -H "Authorization: Bearer sk-gateway-master-0001"` mostra `max_budget`, `budget_duration` e `spend` da chave do helpdesk.
