# 0006. Governança: chave virtual por consumidor, com orçamento e limite de requisições no gateway

- Status: aceita
- Data: 2026-12-01
- Nível: solução

## Contexto

Na v1, as chaves dos providers ficam no ambiente da aplicação, e nada limita gasto nem volume: o relatório que morre na borda gasta ~US$ 0,85 sem ninguém receber o resultado (dor 1), e um laço descontrolado em qualquer feature só pararia na fatura. O ADR 0001 fixou um teto corporativo de US$ 100 por 30 dias para o helpdesk. O requisito 5 pede pelo menos uma chave com orçamento e uma com limite de requisições, e que uma requisição fora do limite seja recusada **antes de chegar ao provider**.

Para orçamento funcionar, o gateway precisa saber o preço dos modelos simulados. O LiteLLM não os conhece e, sem declaração, calcula custo zero e nunca estoura um orçamento.

## Opções consideradas

1. Controlar gasto e volume na aplicação (contadores no `app/`).
2. Limites globais no gateway, sem chave por consumidor.
3. Chaves virtuais por consumidor no gateway, cada uma com orçamento, limite de requisições e lista de capacidades permitidas.

## Decisão

Opção 3. A opção 1 espalharia a regra por cada serviço que usar IA (o problema da v1), e a opção 2 não diz de quem é o gasto.

- **Preços:** cada destino em `gateway/config.yaml` declara `input_cost_per_token` e `output_cost_per_token`, copiados da tabela do `provider-fake/README.md`.
- **Chaves** (`gateway/keys.json`), criadas sem passo manual pelo `bootstrap_keys.py` a cada subida do gateway (cria se não existe; se existe, reaplica limites e modelos sem zerar o gasto):

| Chave (alias) | Quem usa | Capacidades | Orçamento | Limite de requisições |
|---|---|---|---|---|
| `helpdesk-app` (`HELPDESK_GATEWAY_KEY`) | a aplicação | as 4 primárias | US$ 100 / 30 dias (ADR 0001) | 600 por minuto (o relatório do mês usa 34) |
| `demo-budget` (`sk-demo-budget-0001`) | roteiro de governança | `classify-ticket` | US$ 0,0001 / 30 dias | — |
| `demo-rpm` (`sk-demo-rpm-0001`) | roteiro de governança | `classify-ticket` | — | 2 por minuto |

As chaves de demonstração existem porque os valores reais da chave da aplicação só estouram com volume de produção: US$ 100 equivalem a cerca de 118 relatórios do mês. O mecanismo é o mesmo; só o número muda. US$ 0,0001 deixa passar uma classificação (~US$ 0,00015 medido) e recusa a seguinte.

- **Recusa:** acima do orçamento, o gateway responde 429 `budget_exceeded`; acima do rpm, 429 `Rate limit exceeded`. As duas checagens acontecem na autenticação da requisição, antes do roteamento, então a recusa não gera chamada ao provider.
- **Master key** (`LITELLM_MASTER_KEY`) só no gateway, usada pelo bootstrap e pela administração.

## Consequências

- Gasto e volume ficam com dono (a chave), registrados no banco do gateway (ADR 0007) e consultáveis em `/key/info`.
- Um consumidor novo de IA ganha uma chave com teto próprio, sem tocar nos outros.
- Se a chave da aplicação estourar o teto, as quatro features passam a receber 429 do gateway, e a aplicação responde 503 "Serviço de IA indisponível". Estourar o teto corporativo é um evento de negócio, não técnico: a resposta é revisar o ADR 0001.
- O gasto persiste entre reinícios (volume `gateway-db`). Para repetir o roteiro de orçamento, o README zera o gasto da chave de demonstração com a master key.

## Evidência

Roteiro de governança do README (também em `pytest tests/acceptance -k "orcamento or limite"`):

- `demo-budget`: 1ª chamada 200, 2ª 429 `"Budget has been exceeded! Key=demo-budget ... Current cost: 0.0001474..., Max budget: 0.0001"`; `/admin/calls` fica em 1 chamada.
- `demo-rpm`: 200, 200 e 429 `"Rate limit exceeded ... Limit type: requests. Current limit: 2"`; `/admin/calls` fica em 2 chamadas.
