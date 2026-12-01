# 0008. Timeout explícito em duas camadas e retry só no gateway

- Status: aceita
- Data: 2026-12-01
- Nível: software

## Contexto

Na v1 nenhuma chamada tem timeout ou retry configurados: valem os padrões dos SDKs. Medido no container da v1, `openai` 3.19.0 e `anthropic` 1.8.0 usam `Timeout(connect=5, read=600, write=600, pool=600)` e `max_retries=2`, ou seja, até 3 tentativas de 600 s cada contra uma borda que desiste em 30 s. Com `openai` em `timeout`, a F1 terminou em 504 da borda aos 30,04 s, enquanto a thread da aplicação seguia presa esperando.

Retries configurados em mais de uma camada se multiplicam: 3 tentativas no SDK × 3 no gateway viram 9 chamadas ao provider por requisição.

## Opções consideradas

1. Retry e timeout na aplicação (SDK), gateway só roteando.
2. Retry e timeout no gateway, aplicação com os padrões do SDK.
3. Retry só no gateway (`max_retries=0` no SDK da aplicação), e timeout nas duas camadas: no gateway por tentativa, na aplicação como orçamento total da chamada.

## Decisão

Opção 3.

**No gateway** (`gateway/config.yaml`), por tentativa e por destino:

| Capacidade | Timeout por tentativa | Por quê |
|---|---|---|
| `classify-ticket`, `extract-order` | 4 s | o `large` responde em ~1,1 s |
| `draft-reply` | 4 s (`stream_timeout`: até o primeiro trecho e entre trechos) | primeiro token em ~0,8 s, trechos a cada ~0,1 s |
| `summarize-topics` | 15 s | um lote leva ~9,8 s no `large` |

Retry (`router_settings`): `num_retries: 2` com `retry_policy` por tipo de erro. 500, 429 e 503 são transitórios e ganham até 2 retries com o backoff exponencial do LiteLLM (0,5 s, 1 s, ... + jitter de até 0,75 s; no 429 vale o `Retry-After` do provider, 2 s). Timeout não ganha retry: insistir num destino travado estoura o orçamento de latência, então o gateway vai direto ao fallback. 400 e 401 não ganham retry (tentar de novo não melhora). `disable_cooldowns: true` faz cada requisição percorrer a cadeia inteira, de forma previsível e auditável no `/admin/calls` (circuit breaker está fora do escopo).

**Número máximo de tentativas por destino** (o mesmo no README):

| Destino | Erro 500/429/503 | Timeout |
|---|---|---|
| Primário | 3 (1 + 2 retries) | 1 |
| Fallback técnico (`-alt`) | 3 | 1 |
| Modelo fraco (`-weak`, só F1, F2, F3) | 3 | 1 |

**Na aplicação** (`app/helpdesk/main.py`, `TIMEOUTS`), o SDK `openai` aponta para o gateway com `max_retries=0` e um timeout por capacidade que é o orçamento total da chamada, já contando retries e fallbacks dentro do gateway: 12 s para F1, F2 (até o primeiro trecho e entre trechos) e F4, abaixo dos 15 s exigidos e dos 30 s da borda; 50 s por lote na F3, dentro do prazo de 55 s da tarefa (ADR 0004). Estourado o timeout, a aplicação devolve 503 explícito, ou `failed` com motivo na F3.

## Consequências

- Nenhuma requisição chega aos 30 s da borda, e nenhuma síncrona passa de ~12 s.
- Quem pede uma chamada sabe o pior caso: F1 com o primário em `timeout` responde em ~5,2 s (4 s de timeout + ~1,1 s no `-alt`); com os dois providers em `timeout`, 503 em ~12 s.
- O pior caso de chamadas ao provider por requisição é conhecido: 9 (3 destinos × 3 tentativas), e não 27 ou 81 por retries multiplicados.
- Quando a aplicação desiste por timeout, o gateway ainda pode concluir a cadeia por alguns segundos: o custo de chamadas já em voo, limitado pelos timeouts por tentativa.

## Evidência

- `/admin/calls` com o primário da F1 em `error_500`: 3× `gpt-fake-large` 500 espaçadas pelo backoff (~1,2 s e ~1,2 s de intervalo), depois 1× `claude-fake-large` 200.
- Com o primário da F1 em `error_429`: 3 tentativas espaçadas ~2,5 s (Retry-After 2 s + jitter), depois o `-alt`.
- Com o primário da F1 em `timeout`: 1× `gpt-fake-large` (504 registrado pelo provider, abandonada aos 4 s), depois 1× `claude-fake-large` 200; resposta em ~5,2 s pela borda.
- `pytest tests/acceptance -k timeout`: F1 responde em ≤ 15 s com o primário travado e com os dois providers travados.
