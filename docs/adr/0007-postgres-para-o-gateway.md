# 0007. Adicionar um Postgres dedicado ao gateway (serviço gateway-db)

- Status: aceita
- Data: 2026-12-01
- Nível: software

## Contexto

O requisito 5 pede chaves virtuais, pelo menos uma com orçamento e uma com limite de requisições, criadas sem passo manual. No LiteLLM Proxy, chaves virtuais, orçamento e gasto acumulado só existem com um banco configurado (`database_url`): sem banco, o proxy aceita apenas a chave mestra e não tem onde guardar `spend` nem `max_budget`. As restrições do desafio exigem um ADR para todo serviço do compose além de `app` e `gateway`.

## Opções consideradas

1. Sem banco: só a chave mestra. Não atende chave virtual nem orçamento.
2. Banco compartilhado com outra peça: não há outra peça com banco no sistema.
3. Postgres dedicado ao gateway, imagem pública `postgres:16-alpine`, com volume nomeado.

## Decisão

Opção 3: serviço `gateway-db`, usado só pelo `gateway`, sem porta exposta no host. O gateway roda as migrações do próprio schema na subida. O volume `gateway-db` guarda chaves e gasto entre reinícios do gateway, o que faz o orçamento sobreviver à troca de modelo (`docker compose restart gateway`).

## Consequências

- Mais uma peça para operar (backup, versão), justificada só pela governança de chaves.
- O gasto acumulado persiste entre execuções. Para zerar o ambiente: `docker compose down -v`.
- A aplicação não conhece esse banco; só o gateway fala com ele.

## Evidência

- `docker compose ps` mostra `gateway-db` saudável (`pg_isready`).
- `curl -s localhost:4000/health/readiness` responde `"db": "connected"`.
- O roteiro de governança do README só funciona porque o gasto e o contador de requisições das chaves ficam registrados.
