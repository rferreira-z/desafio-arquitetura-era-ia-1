# 0004. Decidir o modo de execução de cada feature pelo contrato: síncrono, streaming ou assíncrono

- Status: aceita
- Data: 2026-12-01
- Nível: solução

## Contexto

Na v1 as quatro features respondem de forma síncrona, com o resultado no corpo. Isso funciona para duas delas e quebra as outras duas (Diagnóstico da v1):

- F3 morre na borda: 504 em 30,0 s, enquanto o trabalho real leva ~331 s (34 lotes de ~9,8 s em série), e continua rodando sem ninguém esperar (dor 1).
- F2 deixa o atendente 15,96 s olhando para uma tela parada: o primeiro byte só sai quando os 606 tokens terminam (dor 2).

A borda (`edge/nginx.conf`, que não pode mudar) encerra com 504 qualquer requisição que passe 30 s sem enviar um byte. Esse é o orçamento de latência real de qualquer resposta síncrona.

Números do provider simulado que pesam: `large` com 800 ms até o primeiro token e 40 tokens/s; classify e extract devolvem ~12–20 tokens (~1,1 s); suggest devolve ~606 tokens (~16 s); um lote de topics devolve ~358 tokens (~9,8 s), e o mês tem 34 lotes, porque 5.000 tickets não cabem na janela de 8.000 tokens.

As perguntas da árvore de decisão, aplicadas a cada feature: **alguém está esperando agora?**, **cabe no orçamento de latência?** e **é consumível aos poucos?**

## Opções consideradas

1. Tudo síncrono (v1).
2. Tudo assíncrono, com fila e worker para as quatro.
3. Um modo por feature, decidido pelas três perguntas.

## Decisão

Opção 3. A opção 1 é o problema. A opção 2 cobraria estado distribuído e peças a operar de features que respondem em ~1 s, e pioraria a experiência de quem está esperando na tela.

### F1 Classificar ticket: síncrono, com timeout explícito

- *Alguém está esperando agora?* Sim: o cliente, na abertura do ticket, esperando a confirmação.
- *Cabe no orçamento de latência?* Sim: ~1,1 s no provider e ~1,4 s pela borda, contra o requisito de 3 s e os 30 s da borda.
- *É consumível aos poucos?* Não: saída curta, de valores fixos (`category`, `priority`). Meia classificação não serve para nada.

Síncrono é o mais simples que atende. Timeout explícito de 12 s na aplicação (ADR 0008): com o primário travado, a F1 responde pelo fallback (medido: 5,2 s) ou devolve 503 explícito, sempre abaixo dos 15 s.

### F2 Sugerir resposta: streaming (SSE)

- *Alguém está esperando agora?* Sim: o atendente, olhando a tela.
- *Cabe no orçamento de latência?* Não como resposta inteira: ~16 s até o último token. Cabe nos 30 s da borda, mas não na experiência (primeiro trecho em até 1,5 s).
- *É consumível aos poucos?* Sim: é texto longo, e o atendente começa a ler e editar assim que ele aparece.

Streaming muda a espera percebida sem mudar o tempo total: primeiro trecho em ~0,87 s pela borda, texto completo em ~18 s. Assíncrono não serviria, porque o atendente está esperando agora e quer ler enquanto o texto chega, não buscar o resultado depois. O formato é `text/event-stream` com `data: {"chunk": ...}` e `event: end`. Um erro depois que o 200 foi enviado vira `event: error` dentro do stream. Se o gateway falha antes de gerar qualquer texto (já depois dos fallbacks), a aplicação ainda devolve um 503 HTTP, porque espera o primeiro trecho antes de abrir a resposta.

Para o stream chegar aos poucos, nada no caminho pode acumular a resposta. A aplicação envia `X-Accel-Buffering: no`, que desliga o buffer do nginx da borda para essa resposta sem alterar `edge/nginx.conf`, e `Cache-Control: no-cache`. O gateway repassa os trechos do provider assim que chegam.

### F3 Relatório de temas: assíncrono (Asynchronous Request-Reply)

- *Alguém está esperando agora?* Não: um painel interno pede, e "ninguém fica esperando olhando para ele".
- *Cabe no orçamento de latência?* Não: em série, ~331 s; mesmo com os lotes em paralelo, ~10–30 s fica no limite dos 30 s da borda, sem margem para retry ou fallback.
- *É consumível aos poucos?* Não: o resultado só faz sentido agregado (contagens somadas entre lotes, exemplos por tema).

O painel roda no navegador e não expõe callback, então webhook está descartado: o padrão é **Asynchronous Request-Reply**. `POST /reports/topics` responde 202 em ~0,04 s com `Location: /reports/topics/status/{id}` e `Retry-After: 5`. O status responde 200 com `{"state": "pending|running", "progress": "1800/5000"}` e, quando a tarefa termina, 303 apontando para `/reports/topics/{id}`. Uma falha vira `{"state": "failed", "reason": ...}`.

Streaming não resolveria: manteria a conexão aberta por um trabalho que ninguém acompanha, e um relatório agregado não é consumível aos poucos. Seria resolver o requisito por acidente.

A tarefa processa os 34 lotes em paralelo (concorrência 34, configurável em `main.py`), concluindo o mês em ~12 s no modo normal e ~27 s com o primário em `timeout`. Tem prazo máximo de 55 s: se não termina, é cancelada e vai para `failed` com motivo, abaixo dos 60 s exigidos. Se um lote falha depois dos retries e fallbacks do gateway, os outros são cancelados (o relatório é tudo ou nada), o que também para de gastar tokens à toa (a dor 1). O estado vive em memória no processo da aplicação (ADR 0010).

### F4 Extrair dados do pedido: síncrono, com timeout explícito

- *Alguém está esperando agora?* Sim: a automação de troca e devolução, que chama e segue o fluxo com o resultado.
- *Cabe no orçamento de latência?* Sim: ~1,1 s.
- *É consumível aos poucos?* Não: são dois campos estruturados, e um campo parcial é pior que nenhum.

Síncrono com timeout explícito de 12 s. Quando não há modelo confiável, a resposta é um 503 explícito (ADR 0005), que a automação sabe tratar, nunca um dado inventado.

## Consequências

- F2 e F3 mudaram de contrato depois da tag `v2-decoupled`. A suíte de caracterização das tags guarda o comportamento antigo; na main, ela fixa o mesmo conteúdo no contrato novo.
- F3 passa a ter estado (tarefas em memória), com os limites descritos no ADR 0010.
- F2 mantém uma conexão aberta por ~18 s por sugestão; é o custo aceito para o atendente ler enquanto o texto chega.
- Nenhuma requisição depende mais de terminar em 30 s: as síncronas têm teto de 12 s, o stream envia bytes desde ~0,9 s, e o relatório responde em milissegundos.

## Evidência

- `pytest tests/acceptance -k "f1_resultado or f2_primeiro or f3_aceita"`: F1 ≤ 3 s; primeiro trecho da F2 ≤ 1,5 s e antes da metade do total; F3 aceita em ≤ 1 s, com relatório de `total_tickets` 5000 e 34 chamadas `topics` em `/admin/calls`.
- `curl -sN` na F2 pela borda mostra os trechos chegando ao longo de ~18 s (quartis de chegada medidos: 0,9 / 5,2 / 9,5 / 13,8 s), não em bloco.
- `pytest tests/acceptance -k "midstream"`: com `midstream_error` no primário da F2, o stream termina com `event: error` e `{"ticket_id": "TK-00042", "message": "A geração foi interrompida"}`.
- `pytest tests/acceptance -k "providers_fora"`: com os dois providers em `error_500`, o relatório chega a `failed` com motivo em ~14 s.
