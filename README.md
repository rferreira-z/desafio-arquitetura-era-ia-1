# Helpdesk com IA: da integração frágil à arquitetura resiliente

Entrega do desafio [devfullcycle/desafio-arquitetura-era-ia-1](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1) (o enunciado continua lá).

Marcos no git: tag `v1-coupled` (a aplicação recebida + testes de caracterização), tag `v2-decoupled` (refatorada atrás do gateway, mesmo comportamento) e branch `main` (modo de execução decidido por feature).

## Visão geral

O helpdesk pede **capacidades lógicas** (`classify-ticket`, `draft-reply`, `summarize-topics`, `extract-order`) a um **AI Gateway self-hosted** (LiteLLM Proxy, serviço `gateway`), e não conhece mais modelo, provider, formato de API nem chave de provider. Na aplicação, o acesso ao gateway fica num único componente, `adapters.gateway_client`, atrás da porta `ports.LLMGateway`, e só o ponto de composição (`main`) o importa. O gateway decide o modelo físico, guarda as chaves dos providers, aplica orçamento e limite de requisições por chave virtual, e faz timeout, retry com backoff e fallback. Cada feature roda no modo que o contrato dela pede: F1 e F4 síncronas com timeout explícito, F2 em streaming (SSE), F3 assíncrona (Asynchronous Request-Reply).

**Quando um provider cai**, o gateway tenta o primário até 3 vezes (com backoff; 1 vez se for timeout) e passa para o modelo `large` equivalente do outro provider, que dá a mesma saída: as quatro features continuam respondendo, e quem consome não percebe a troca. **Se nenhum modelo `large` estiver disponível**, a decisão é de produto, por feature: classificação, sugestão e relatório respondem com o modelo `mini` (qualidade medida e aceitável para quem consome), e a extração falha com 503 explícito, porque o `mini` troca o número do pedido pelo da nota fiscal em 14% dos tickets e alimentaria uma automação sem revisão humana.

```text
cliente ──► edge (nginx, :8000) ──► app (FastAPI, :8080) ──► gateway (LiteLLM, :4000) ──► provider-fake (:8090)
                                                                   │                     openai / anthropic
                                                                   └──► gateway-db (Postgres: chaves e gasto)
```

## Diagnóstico da v1

Reproduzido na tag `v1-coupled` (`app/` idêntico ao do repositório base), pela borda (`localhost:8000`), em 2026-12-01. Os trechos de código citados são os da tag.

### Dor 1: o relatório mensal de temas nunca termina

```bash
curl -s -X POST localhost:8090/admin/reset
curl -s -o /dev/null -w "status=%{http_code} total=%{time_total}s\n" -X POST localhost:8000/reports/topics \
  -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-31"}'
curl -s "localhost:8090/admin/calls?last=5000"   # repetido nos minutos seguintes
```

**Observado:** `status=504 total=30.04s`, a borda desistiu. No `/admin/calls`, logo depois do 504 havia 4 chamadas `anthropic claude-fake-large topics`, 7 aos +30 s e 10 aos +60 s. O trabalho continuou sem ninguém esperar: **34 chamadas** de 10:50:44 a 10:56:07 (~5,5 min), **222.114 tokens de entrada e 12.162 de saída, ~US$ 0,85** pagos por um relatório que ninguém recebeu.

**Causa:** `app/helpdesk/report.py:15-18` processa os 34 lotes de 150 tickets **em série** (`for first in range(...)`, ~9,8 s cada, ~331 s no total) dentro de uma rota síncrona (`main.py:30-32`). A borda encerra em 30 s sem bytes (`edge/nginx.conf`, `proxy_read_timeout 30s`), mas a requisição desistida não cancela o trabalho: a thread do FastAPI segue chamando o provider até o fim.

### Dor 2: a sugestão de resposta deixa o atendente esperando sem ver nada

```bash
curl -sN -o /dev/null -w "status=%{http_code} ttfb=%{time_starttransfer}s total=%{time_total}s ctype=%{content_type}\n" \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

**Observado:** `status=200 ttfb=15.96s total=15.96s ctype=application/json`: o primeiro byte só chega quando o texto inteiro termina. No `/admin/calls`: `anthropic claude-fake-large suggest stream=false`, 606 tokens de saída, 15.953 ms.

**Causa:** `app/helpdesk/suggestion.py:6` chama `llm.call_anthropic`, que usa `messages.create` sem streaming (`llm.py:21`), e a rota devolve o JSON completo (`main.py:20-22`). São 606 tokens a 40 tokens/s retidos até o fim.

### Dor 3: com um provider fora do ar ou travado, parte do helpdesk para

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" -d '{"provider":"anthropic","mode":"error_500"}'
# chama as 4 features (corpos como nos exemplos acima; F3 com um dia)
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" -d '{"provider":"openai","mode":"timeout"}'
# chama F1 e F2
```

**Observado com `anthropic` em `error_500`:** F1 200 (1,09 s), **F2 500** (1,34 s), F4 200 (1,09 s), **F3 500** (1,36 s). No `/admin/calls`: 3× `claude-fake-large suggest 500` e 3× `claude-fake-large topics 500` (os 2 retries padrão do SDK), sem nenhum outro destino. **Com `openai` em `timeout`:** **F1 504 da borda em 30,04 s** (a chamada `gpt-fake-large classify` fica pendurada no provider), enquanto a F2 respondeu 200.

**Causa:** cada feature está amarrada a um provider em `config.py:10-13` e chama o SDK dele direto (`llm.py:8-9`), sem destino alternativo. Nenhuma chamada tem timeout nem retry configurados: valem os padrões dos SDKs, medidos no container (`openai` 3.19.0 e `anthropic` 1.8.0): `Timeout(connect=5, read=600, write=600, pool=600)` e `max_retries=2`, ou seja, até 3 × 600 s contra uma borda que desiste em 30 s.

### Dor 4: trocar o modelo de uma feature exige mudar código e reconstruir

```bash
sed -i '' 's/CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
docker compose restart app            # e uma classificação
curl -s "localhost:8090/admin/calls?last=1"
docker compose up -d --build --wait app   # e outra classificação
curl -s "localhost:8090/admin/calls?last=1"
git checkout app/helpdesk/config.py   # alteração desfeita antes da tag v1-coupled
```

**Observado:** depois do `restart`, a classificação continuou em `gpt-fake-large`; só depois do rebuild da imagem (21,4 s) apareceu `gpt-fake-mini`.

**Causa:** o nome do modelo físico está no código (`app/helpdesk/config.py:10-13`), e o código é copiado para dentro da imagem (`app/Dockerfile`, `COPY helpdesk ./helpdesk`). Trocar de modelo é mudar código, reconstruir e reimplantar. As chaves dos providers também estão no ambiente da aplicação (`config.py:3-4`, `env_file: .env` no serviço `app`).

## Como rodar

Pré-requisitos: Docker com Compose v2, e Python 3.12+ para os testes e a métrica (ou [uv](https://docs.astral.sh/uv/), que dispensa instalar dependências).

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

O gateway roda a imagem amd64 do LiteLLM (ADR 0002). Em Apple Silicon ela é emulada, e a primeira subida pode levar ~1–2 min. Serviços: `provider-fake`, `edge`, `app`, `gateway` e `gateway-db`. Para zerar tudo, inclusive o gasto registrado das chaves: `docker compose down -v`.

**Testes de caracterização** (contra o compose no ar, pela borda):

```bash
pip install -r tests/requirements.txt   # uma vez
pytest tests/characterization -v
# ou, com uv:  uvx --from pytest==8.3.4 pytest tests/characterization -v
```

Nas tags `v1-coupled` e `v2-decoupled`, a suíte é idêntica e fixa o comportamento síncrono da v1. Na `main`, F2 e F3 mudaram de contrato (ADR 0004), e os testes delas fixam o mesmo conteúdo no contrato novo.

**Testes de aceite** (fluxos, fallbacks, falhas e governança, conferidos no `/admin/calls`; ~4 min):

```bash
pytest tests/acceptance -v
```

**Métrica de acoplamento:**

```bash
pip install -r metrics/requirements.txt   # uma vez (matplotlib)
python metrics/coupling.py app/helpdesk main
# ou: uv run metrics/coupling.py app/helpdesk main

# medir uma tag: o script da main sobre um checkout da tag
git worktree add ../v1 v1-coupled
python metrics/coupling.py ../v1/app/helpdesk v1-coupled
```

Grava `metrics/results/<nome>.csv` (`component,ca,ce,i,a,d`) e `metrics/results/<nome>.png` (A × I com a Main Sequence).

## Métrica

Régua do requisito 3, aplicada às três versões. Os gráficos são [v1-coupled.png](metrics/results/v1-coupled.png), [v2-decoupled.png](metrics/results/v2-decoupled.png) e [main.png](metrics/results/main.png). O piloto está em [pilot.png](metrics/results/pilot.png).

| Componente | v1-coupled (I / A / D) | v2-decoupled (I / A / D) | main (I / A / D) |
|---|---|---|---|
| `config` | 0.00 / 0.00 / **1.00** | — | — |
| `llm` | 0.20 / 0.00 / **0.80** | — | — |
| `schemas` | 0.00 / 0.00 / **1.00** | 0.00 / 0.00 / **1.00** | 0.00 / 0.00 / **1.00** (declarado) |
| `ports` | — | 0.14 / 1.00 / 0.14 | 0.14 / 1.00 / 0.14 |
| `adapters.gateway_client` | — | 0.50 / 0.00 / 0.50 | 0.50 / 0.00 / 0.50 |
| `tickets` → `adapters.ticket_file` | 0.50 / 0.00 / 0.50 | 0.67 / 0.00 / 0.33 | 0.67 / 0.00 / 0.33 |
| features (`classification`, `suggestion`, `extraction`, `report`) | 0.75–0.80 / 0.00 / 0.20–0.25 | 0.67 / 0.00 / 0.33 | 0.67 / 0.00 / 0.33 |
| `jobs` | — | — | 0.50 / 0.00 / 0.50 |
| `main` | 1.00 / 0.00 / 0.00 | 1.00 / 0.00 / 0.00 | 1.00 / 0.00 / 0.00 |

**Leitura.**

- **v1:** três componentes na zona de dor. `config` (Ca 6) e `llm` (Ca 4) são o problema real: guardam o que mais muda (modelo físico, chave, SDK, formato) nos componentes mais estáveis, e todas as features dependem deles.
- **v1 → v2:** `config` e `llm` não foram "consertados", foram **dissolvidos**. Modelo, chave e formato foram para o gateway; a leitura do ambiente foi para o ponto de composição. As features passaram a depender de `ports`, que nasceu perto do canto ideal (A = 1, I = 0,14). O D das features subiu de 0,25 para 0,33, e o ganho está em *de quem* elas dependem (abstração estável no lugar de detalhe concreto), não no número isolado. No piloto, `ports` nasceu na zona de dor (A = 0,33) por carregar exceções concretas; a métrica apontou, e o plano foi revisado ([docs/refactoring-plan.md](docs/refactoring-plan.md), seção 6).
- **v2 → main:** a mudança de modo de execução não alterou a estrutura de dependências. Entrou `jobs` (estado das tarefas assíncronas), concreto e importado só pelo `main`, em I = 0,50.

**Exceções declaradas:** só `schemas`, estável por natureza (tipos de valor do contrato fixado pelo enunciado), justificado no [ADR 0009](docs/adr/0009-leitura-da-metrica-de-acoplamento.md). `adapters.gateway_client` e `jobs` estão em I = 0,50, na fronteira mas fora da zona (I não é menor que 0,5), e não são exceção.

**Componente que chama o gateway:** `app/helpdesk/adapters/gateway_client.py` (`adapters.gateway_client`), importado só por `app/helpdesk/main.py` (o ponto de composição). Nenhuma feature o importa; elas recebem a porta `ports.LLMGateway` no construtor.

## Tabela de capacidades

| Capacidade lógica | Feature | Modelo primário | Fallback técnico | Política com modelo fraco | Máx. de tentativas por destino |
|---|---|---|---|---|---|
| `classify-ticket` | F1 Classificar | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | **aceita** `openai/gpt-fake-mini` | primário 3, técnico 3, fraco 3 |
| `draft-reply` | F2 Sugerir | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | **aceita** `openai/gpt-fake-mini` | primário 3, técnico 3, fraco 3 |
| `summarize-topics` | F3 Relatório | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | **aceita** `openai/gpt-fake-mini` | primário 3, técnico 3, fraco 3 |
| `extract-order` | F4 Extrair | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | **não aceita** (falha explícita) | primário 3, técnico 3 |

- **Tentativas:** 3 = 1 tentativa + 2 retries para erros transitórios (500, 429, 503), com backoff exponencial (0,5 s, 1 s + jitter de até 0,75 s; no 429, o `Retry-After` do provider). Em **timeout**, 1 tentativa por destino: o gateway passa direto ao próximo. A aplicação não faz retry (`max_retries=0`).
- **Timeout por tentativa no gateway:** 4 s (F1, F2, F4) e 15 s (F3). **Timeout total na aplicação:** 12 s (F1, F2, F4) e 50 s por lote na F3, que tem prazo de 55 s (ADR 0008).
- Configuração em [gateway/config.yaml](gateway/config.yaml). ADRs: [0003](docs/adr/0003-capacidades-logicas-e-modelos-fisicos.md), [0005](docs/adr/0005-politica-de-fallback.md) e [0008](docs/adr/0008-timeouts-e-retries.md).

## Tabela de fallback

O que acontece **quando não há nenhum modelo `large` disponível** (ex.: `gpt-fake-large` e `claude-fake-large` em `error_500`):

| Feature | Resposta | Status | Por quê (evidência no ADR 0005) |
|---|---|---|---|
| F1 Classificar | classificação feita pelo `gpt-fake-mini` | **200** | o `mini` classifica igual ao `large` em 5.000/5.000 tickets |
| F2 Sugerir | sugestão do `gpt-fake-mini`, em SSE até `event: end` | **200** (`text/event-stream`) | texto mais curto (~1.000 contra ~2.400 caracteres), revisado por um atendente |
| F3 Relatório | relatório feito pelo `gpt-fake-mini` | **202**, depois status **303** e resultado **200** | mesmos temas e contagens em 34/34 lotes |
| F4 Extrair | `{"detail": "Extração indisponível: nenhum modelo confiável respondeu. Nada foi extraído; tente novamente mais tarde."}`, sem chamar o `mini` | **503** | o `mini` erra 30,7% (14,3% com o número da nota fiscal no lugar do pedido), numa automação sem revisão humana |

Com **os dois providers inteiros** fora (`error_500`): F1, F2 e F4 respondem **503** `{"detail": ...}` em até ~12 s, e a tarefa da F3 chega a `failed` com `reason` em ~14 s.

## Fluxos

Para cada feature, o modo escolhido ([ADR 0004](docs/adr/0004-modo-de-execucao-por-feature.md)) e como consumir. Sempre pela borda.

### F1 Classificar ticket: síncrono

```bash
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","category":"delivery","priority":"high"}   (~1,4 s)
```

Erros: 422 (entrada inválida), 502 (saída do modelo fora dos valores permitidos), 503 (IA indisponível depois dos fallbacks ou do timeout de 12 s).

### F2 Sugerir resposta: streaming (SSE)

```bash
curl -sN -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

```text
data: {"chunk": "Olá!"}
data: {"chunk": " Sin"}
...
event: end
data: {"ticket_id": "TK-00042"}
```

Primeiro trecho em ~0,9 s, texto completo em ~18 s. A sugestão é a concatenação dos `chunk`. Erro no meio do stream (o 200 já foi enviado) vira `event: error` com `data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}`, e o stream termina. Se a IA falha antes do primeiro trecho (depois dos fallbacks), a resposta é **503** JSON, porque o status ainda não foi enviado. Cabeçalhos: `Content-Type: text/event-stream`, `Cache-Control: no-cache` e `X-Accel-Buffering: no`, que desliga o buffer do nginx da borda.

### F3 Relatório de temas: assíncrono (Asynchronous Request-Reply)

```bash
curl -si -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
# HTTP/1.1 202 Accepted
# location: /reports/topics/status/ffc300b30f57
# retry-after: 5
# {"id":"ffc300b30f57","state":"pending","progress":"0/5000"}

curl -si localhost:8000/reports/topics/status/ffc300b30f57
# 200 {"state":"running","progress":"1800/5000"}           (enquanto roda; com Retry-After: 5)
# 303 See Other, location: /reports/topics/ffc300b30f57    (quando termina)
# 200 {"state":"failed","progress":"0/5000","reason":"..."} (se falhar)

curl -sL localhost:8000/reports/topics/status/ffc300b30f57   # -L segue o 303 até o resultado
curl -s localhost:8000/reports/topics/ffc300b30f57
# 200 {"start":"2026-08-01","end":"2026-08-31","total_tickets":5000,"topics":[...]}
```

O pedido é aceito em ~0,04 s, e o mês inteiro fica pronto em ~12 s (os 34 lotes em paralelo). Campos além do contrato sugerido: `id` no corpo do 202, `progress` (tickets processados / total) e `reason` (motivo da falha). Período inválido continua respondendo **422** na hora. Status ou resultado de id desconhecido, ou resultado ainda não pronto: **404**. Uma tarefa que não termina em 55 s é cancelada e vai para `failed`. O estado vive em memória (ADR 0010): reiniciar o `app` perde as tarefas.

### F4 Extrair dados do pedido: síncrono

```bash
curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00002", "text": "Tenho aqui a nota fiscal 530720. O produto veio quebrado na caixa, pedido #605065."}'
# 200 {"ticket_id":"TK-00002","order_number":"#605065","product":null}   (~1,1 s)
```

Erros: 422, 502 (número de pedido em formato inválido) e **503** "Extração indisponível..." quando não há modelo `large` disponível (nunca responde com o `mini`).

## Troca de modelo

Trocar o modelo físico de uma capacidade é só configuração do gateway. Exemplo: passar a classificação para o `gpt-fake-mini`.

1. **Arquivo:** [gateway/config.yaml](gateway/config.yaml).
2. **O que alterar:** no bloco `- model_name: classify-ticket` (o primeiro do arquivo), troque a linha `model: openai/gpt-fake-large` por `model: openai/gpt-fake-mini`. Para trocar de provider, altere também `api_base` e `api_key` no mesmo bloco (copie de um bloco do outro provider) e os preços por token.
3. **Comando:**

```bash
docker compose restart gateway
docker compose up -d --wait gateway    # espera o gateway ficar saudável (~30 s; mais em Apple Silicon)
```

4. **Conferir:** a próxima chamada aparece com o modelo novo, e o `app` não foi reiniciado:

```bash
docker inspect -f '{{.State.StartedAt}}' $(docker compose ps -q app)   # antes e depois: igual
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-1", "text": "Meu pedido não chegou"}'
curl -s "localhost:8090/admin/calls?last=1"                            # "model": "gpt-fake-mini"
```

Para desfazer, volte a linha para `openai/gpt-fake-large` e reinicie o gateway de novo. Atenção: com um `mini` no primário, a suíte de caracterização deixa de passar na F2 e na F4, porque o `mini` muda as saídas fixadas.

## Roteiro de governança

As chaves são criadas automaticamente na subida do gateway ([gateway/keys.json](gateway/keys.json), [ADR 0006](docs/adr/0006-governanca-de-chaves-orcamentos-e-limites.md)). A da aplicação (`helpdesk-app`) tem teto de US$ 100 por 30 dias e 600 requisições por minuto; os valores reais só estouram com volume de produção. Por isso a demonstração usa duas chaves com o mesmo mecanismo e limites pequenos: `sk-demo-budget-0001` (orçamento de US$ 0,0001) e `sk-demo-rpm-0001` (2 requisições por minuto).

```bash
# Preparação: provider limpo e gasto da chave de orçamento zerado (o gasto persiste no banco do gateway)
curl -s -X POST localhost:8090/admin/reset > /dev/null
curl -s -X POST localhost:4000/key/update -H "Authorization: Bearer sk-gateway-master-0001" \
  -H "Content-Type: application/json" -d '{"key": "sk-demo-budget-0001", "spend": 0}' > /dev/null

# Atalhos: uma classificação direto no gateway com a chave dada, e a contagem de chamadas no provider
gw() { curl -s -w "\n[HTTP %{http_code}]\n" localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $1" -H "Content-Type: application/json" \
  -d '{"model": "classify-ticket", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}' | cut -c1-200; }
calls() { curl -s "localhost:8090/admin/calls?last=5000" | python3 -c "import json,sys; print('chamadas no provider:', len(json.load(sys.stdin)))"; }

# 1) Recusa por orçamento
gw sk-demo-budget-0001; calls   # HTTP 200, gasta ~US$ 0,00015 e passa do orçamento; chamadas: 1
gw sk-demo-budget-0001; calls   # HTTP 429 "budget_exceeded"; chamadas: continua 1
gw sk-demo-budget-0001; calls   # HTTP 429 de novo; chamadas: continua 1

# 2) Recusa por limite de requisições (2 por minuto)
gw sk-demo-rpm-0001; gw sk-demo-rpm-0001; calls   # HTTP 200 e 200; chamadas: 3
gw sk-demo-rpm-0001; calls                        # HTTP 429 "Rate limit exceeded ... Current limit: 2"; chamadas: continua 3
```

As recusas acontecem no gateway, antes do roteamento: o número de chamadas no `/admin/calls` não aumenta. Para repetir o passo 2, espere a virada do minuto. Para ver o gasto e os limites de qualquer chave: `curl -s "localhost:4000/key/info?key=sk-helpdesk-app-0001" -H "Authorization: Bearer sk-gateway-master-0001"`.

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-providers-aceitos-e-teto-de-gasto.md) | corporativa | Só OpenAI e Anthropic, sempre atrás do gateway; teto de US$ 100 por 30 dias para o helpdesk (~2× o gasto esperado de ~US$ 51/mês). |
| [0002](docs/adr/0002-gateway-litellm-entre-app-e-providers.md) | solução | LiteLLM Proxy self-hosted entre app e providers; chaves só no gateway; imagem amd64 por uma limitação da arm64. |
| [0003](docs/adr/0003-capacidades-logicas-e-modelos-fisicos.md) | solução | Uma capacidade lógica por feature; o gateway mapeia para primário, fallback técnico (`-alt`) e modelo fraco (`-weak`). |
| [0004](docs/adr/0004-modo-de-execucao-por-feature.md) | solução | F1 e F4 síncronas, F2 em streaming SSE e F3 em Asynchronous Request-Reply, cada uma pelas perguntas da árvore de decisão. |
| [0005](docs/adr/0005-politica-de-fallback.md) | solução | Fallback técnico sempre; modelo fraco aceito em F1, F2 e F3 e recusado na F4, com a evidência medida no provider simulado. |
| [0006](docs/adr/0006-governanca-de-chaves-orcamentos-e-limites.md) | solução | Chave virtual por consumidor com orçamento, rpm e capacidades permitidas; preços declarados no gateway; chaves de demonstração. |
| [0007](docs/adr/0007-postgres-para-o-gateway.md) | software | Postgres dedicado (`gateway-db`) porque chaves virtuais e gasto exigem banco no LiteLLM. |
| [0008](docs/adr/0008-timeouts-e-retries.md) | software | Retry só no gateway (até 3 tentativas por destino, nenhuma em timeout); timeout por tentativa no gateway e total na aplicação. |
| [0009](docs/adr/0009-leitura-da-metrica-de-acoplamento.md) | software | Leitura da Main Sequence nas três versões; `schemas` declarado estável por natureza. |
| [0010](docs/adr/0010-tarefas-assincronas-em-memoria.md) | software | Tarefas da F3 como `asyncio` no processo da aplicação, com estado em memória e prazo de 55 s; sem fila nem worker. |

Plano de refatoração, piloto, revisões e handoff para o agente de IA: [docs/refactoring-plan.md](docs/refactoring-plan.md).
