# 0003. Pedir capacidades lógicas por feature; o gateway decide o modelo físico

- Status: aceita
- Data: 2026-12-01
- Nível: solução

## Contexto

Na v1 o nome do modelo físico está no código (`config.CLASSIFICATION_MODEL = "gpt-fake-large"` etc.), e por isso trocar de modelo exige deploy (dor 4). Além disso, as quatro features têm necessidades diferentes, medidas no provider simulado:

- **classify** e **topics**: o `mini` devolve exatamente o mesmo que o `large` (0 de 5.000 tickets diferentes na classificação; 0 de 34 lotes diferentes nos temas).
- **suggest**: o `mini` devolve um texto de ~1.000 caracteres contra ~2.400 do `large` (267 contra 606 tokens), mais curto e diferente em 100% dos casos.
- **extract**: o `mini` erra em 30,7% dos 5.000 tickets: em 14,3% troca o número do pedido pelo da nota fiscal, e em 19,1% perde o produto.

Como a política de fallback com modelo fraco é diferente por feature (ADR 0005), uma capacidade compartilhada por várias features obrigaria todas a herdar a mesma política.

## Opções consideradas

1. Nomes por tamanho (`large`, `mini`): a aplicação continuaria escolhendo qualidade e custo, e a política de fallback não caberia por feature.
2. Uma capacidade genérica (`helpdesk-llm`) para tudo: troca de modelo em bloco, sem poder trocar só o relatório por um modelo mais barato.
3. Uma capacidade lógica por feature, nomeada pelo que ela faz, com grupos auxiliares de fallback que só o gateway conhece.

## Decisão

Opção 3. A aplicação conhece só quatro nomes, montados no ponto de composição (`app/helpdesk/main.py`) e entregues a cada feature no construtor:

| Capacidade lógica (app) | Feature | Primário | Fallback técnico (grupo `-alt`) | Modelo fraco (grupo `-weak`) |
|---|---|---|---|---|
| `classify-ticket` | F1 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | `openai/gpt-fake-mini` |
| `draft-reply` | F2 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `openai/gpt-fake-mini` |
| `summarize-topics` | F3 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `openai/gpt-fake-mini` |
| `extract-order` | F4 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | nenhum (falha explícita) |

- O primário de cada feature é o mesmo da v1, para a refatoração não mudar comportamento (a suíte de caracterização fixa as saídas do `large`), e espalha as features entre os dois providers.
- O fallback técnico é sempre o `large` equivalente do outro provider (mesma saída).
- O modelo fraco é o `gpt-fake-mini`, o mais barato dos dois (US$ 0,15/0,60 por 1M tokens contra US$ 0,80/4,00 do `claude-fake-mini`), e fica no outro provider para as duas features cujo primário é Anthropic.
- Os grupos `-alt` e `-weak` não são capacidades da aplicação: só aparecem em `router_settings.fallbacks` do gateway, e a chave da aplicação só tem acesso aos quatro nomes da tabela.

## Consequências

- Trocar o modelo de uma feature é mudar uma linha `model:` em `gateway/config.yaml` e reiniciar só o gateway.
- Adicionar uma feature nova exige criar a capacidade no gateway e liberar o nome na chave da aplicação: é uma decisão consciente, não um import.
- Quatro capacidades para três modelos distintos parece redundante hoje; é o que permite política e troca de modelo independentes por feature.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/` não retorna nada; `grep -n "CAPABILITY\|capabilit" app/helpdesk/main.py` mostra os quatro nomes lógicos.
- `gateway/config.yaml`: `model_list` com os grupos da tabela e `router_settings.fallbacks`.
- README, "Troca de modelo": após trocar `classify-ticket` para outro modelo e reiniciar só o gateway, a próxima classificação aparece em `/admin/calls` com o modelo novo.
