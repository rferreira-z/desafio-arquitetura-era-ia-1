# 0002. Colocar o LiteLLM Proxy self-hosted entre a aplicação e os providers

- Status: aceita
- Data: 2026-12-01
- Nível: solução

## Contexto

Na v1 a aplicação depende de detalhes concretos e voláteis: dois SDKs (`openai`, `anthropic`), dois formatos de API, nomes de modelo físicos em `config.py` e as chaves dos providers no ambiente do serviço `app`. A métrica da v1 mostra isso: `llm` (os dois SDKs) e `config` (modelos e chaves) estão na zona de dor, com Ca 4 e 6. Trocar o modelo de uma feature exigiu rebuild da imagem (dor 4: `docker compose restart app` continuou chamando `gpt-fake-large`; só `docker compose up -d --build app`, 21 s, trocou para `gpt-fake-mini`).

O desafio exige um gateway self-hosted como serviço `gateway` no compose, com capacidades lógicas, chaves virtuais, orçamento, limite de requisições, timeout, retry com backoff e fallback. O avaliador sobe tudo localmente, então SaaS não serve.

## Opções consideradas

1. **Biblioteca na aplicação** (ex.: o SDK `litellm` importado no `app/`): unifica formatos, mas credenciais, orçamento e resiliência continuam dentro da aplicação, e trocar modelo ainda exige reiniciar o `app`.
2. **Proxy HTTP próprio** escrito para o desafio: controle total, mas seria uma peça a mais para escrever e manter, reimplementando chaves virtuais, orçamento e fallback.
3. **LiteLLM Proxy self-hosted** (`ghcr.io/berriai/litellm:v1.102.1`): fala o formato OpenAI com a aplicação, traduz para OpenAI e Anthropic, e já entrega chaves virtuais, orçamento, rpm, retry com backoff, fallback entre grupos de modelo e custo por token configurável.

## Decisão

Opção 3, na posição **edge → app → gateway → providers**. A aplicação só conhece a URL do gateway (`http://gateway:4000`), a própria chave virtual e os nomes lógicos (ADR 0003). O gateway é o único serviço com `FAKE_OPENAI_KEY` e `FAKE_ANTHROPIC_KEY` (recebe o `.env` por `env_file`; o serviço `app` não recebe mais o `.env`).

Do lado da aplicação, o acesso ao gateway fica num único componente, `adapters.gateway_client`, que implementa a porta `ports.LLMGateway`. Só o ponto de composição (`main`) importa esse adaptador. A aplicação usa o SDK `openai` apontado para o gateway, com `max_retries=0`: retry é responsabilidade do gateway (ADR 0008), e retries em mais de uma camada se multiplicam.

A configuração vive versionada em `gateway/config.yaml` (modelos, preços, timeouts, retries, fallbacks) e `gateway/keys.json` (chaves virtuais), montadas read-only no container. As chaves são criadas sem passo manual por `gateway/bootstrap_keys.py`, que o `gateway/entrypoint.sh` roda assim que o LiteLLM responde. O healthcheck do serviço só passa depois que as chaves existem, então o `app` nunca sobe antes da própria chave.

### Limitação da ferramenta encontrada

A imagem **arm64** do LiteLLM v1.102.1 aborta com `Illegal instruction` ao importar `cryptography` (reproduzido com `docker run --rm --entrypoint sh ghcr.io/berriai/litellm:v1.102.1 -c 'python3 -c "import litellm"'` em Apple Silicon). A imagem amd64 funciona. O serviço declara `platform: linux/amd64`: roda nativa em x86 e emulada (Rosetta) em Apple Silicon, ao custo de uma subida mais lenta do gateway (~30–60 s). Nenhum efeito exigido foi perdido.

## Consequências

- Trocar o modelo físico de uma capacidade é editar `gateway/config.yaml` e rodar `docker compose restart gateway`; o `app` não é reconstruído nem reiniciado (README, "Troca de modelo").
- Credencial, custo, limites e resiliência saem de cada feature e ficam num lugar só.
- O gateway precisa de um banco para chaves virtuais e gasto (serviço `gateway-db`, ADR 0007).
- Um salto de rede a mais por chamada, com overhead pequeno frente aos 800 ms de primeiro token dos modelos `large`.
- O gateway vira ponto único de falha da IA do helpdesk (ADR 0001).

## Evidência

- `docker compose config` mostra `env_file: .env` só em `provider-fake` e `gateway`; o `app` recebe só `GATEWAY_URL` e `GATEWAY_API_KEY`.
- `docker compose logs gateway | grep bootstrap` mostra as chaves criadas na subida.
- Toda chamada de feature aparece em `/admin/calls` com o modelo físico que o gateway escolheu, sem nenhuma referência a modelo físico em `app/` (`grep -rE "gpt-fake|claude-fake" app/` vazio).
