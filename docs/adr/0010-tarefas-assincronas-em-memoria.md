# 0010. Executar as tarefas do relatório no processo da aplicação, com estado em memória

- Status: aceita
- Data: 2026-12-01
- Nível: software

## Contexto

O ADR 0004 decidiu que a F3 é assíncrona (Asynchronous Request-Reply). Alguém precisa executar a tarefa e guardar o estado (`pending`, `running`, `done` com resultado, `failed` com motivo) até o painel buscar. O enunciado deixa explícito que sobreviver a um reinício da aplicação com tarefas em andamento não é cobrado, e que cada serviço novo no compose (fila, banco, worker) precisa de ADR justificado por um requisito. O volume é baixo: alguns relatórios por mês, cada um com 34 chamadas que passam ~10 s esperando o gateway (trabalho de I/O, não de CPU).

## Opções consideradas

1. Fila + worker + armazenamento de estado (ex.: Redis e um worker separado): sobrevive a reinícios e escala horizontalmente, ao custo de duas peças novas para operar.
2. Tabela no Postgres do gateway: misturaria o estado da aplicação com o banco de outra peça (ADR 0007).
3. Tarefas `asyncio` no próprio processo da aplicação, com o estado num registro em memória (`app/helpdesk/jobs.py`).

## Decisão

Opção 3. Nenhum requisito cobra o que as opções 1 e 2 compram (durabilidade, várias réplicas), e o trabalho é I/O, que o event loop da aplicação já atende sem bloquear as outras rotas. `JobRegistry` cria a task, guarda o `Job` por id e aplica o prazo máximo de 55 s (`asyncio.wait_for`): ao estourar, cancela os lotes em voo e marca `failed` com motivo. Toda exceção da tarefa vira `failed` com motivo legível, então nenhuma fica presa em `running`.

## Consequências

- Zero serviços novos para a F3.
- Reiniciar o `app` perde as tarefas em andamento e os resultados prontos: o painel recebe 404 no status e pede de novo. É aceito pelo escopo.
- A aplicação precisa rodar com **uma réplica e um worker do uvicorn**: com mais de um processo, o status poderia cair num processo que não conhece a tarefa. Escalar exige a opção 1 e um novo ADR.
- Os resultados ficam em memória sem expiração. No volume atual (alguns relatórios de ~2 KB por mês) é irrelevante; com volume maior, precisaria de expiração.

## Evidência

- `docker compose config` não tem nenhum serviço além de `provider-fake`, `edge`, `app`, `gateway` e `gateway-db`.
- `pytest tests/acceptance -k providers_fora`: tarefa com os dois providers fora chega a `failed` com motivo em ~14 s; com os dois providers em `timeout`, em ~47 s, nunca presa em `running`.
- `docker compose restart app` seguido de `GET /reports/topics/status/<id antigo>` devolve 404.
