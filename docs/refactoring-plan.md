# Plano de refatoração: da v1-coupled à v2-decoupled

Este documento é o plano vivo da refatoração. A seção 1 a 4 é o plano original, escrito antes de tocar no código. A seção 5 registra o piloto, a seção 6 as revisões e a seção 7 o handoff para o agente de IA. A seção 8 fecha com a medição da v2.

## 1. Ponto de partida medido (v1-coupled)

Medição com `metrics/coupling.py` sobre um checkout da tag (`metrics/results/v1-coupled.csv`):

| component | ca | ce | i | a | d | leitura |
|---|---|---|---|---|---|---|
| classification | 1 | 3 | 0.75 | 0.00 | 0.25 | depende de `llm` e `config` concretos |
| config | 6 | 0 | 0.00 | 0.00 | 1.00 | **zona de dor**: guarda chaves, URLs e nomes de modelo físicos, e todo mundo depende dele |
| extraction | 1 | 3 | 0.75 | 0.00 | 0.25 | idem `classification` |
| llm | 4 | 1 | 0.20 | 0.00 | 0.80 | **zona de dor**: dois SDKs concretos, quatro features penduradas nele |
| main | 0 | 5 | 1.00 | 0.00 | 0.00 | ponto de entrada, instável por natureza |
| report | 1 | 4 | 0.80 | 0.00 | 0.20 | depende de `llm`, `config` e `tickets` concretos |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 | **zona de dor** pela fórmula; tipos de valor do contrato |
| suggestion | 1 | 3 | 0.75 | 0.00 | 0.25 | idem `classification` |
| tickets | 1 | 1 | 0.50 | 0.00 | 0.50 | lê o arquivo direto, caminho vindo de `config` |

A métrica confirma o diagnóstico do README: o que mais muda (provider, modelo, credencial) está nos componentes mais estáveis (`config`, `llm`), dos quais as features dependem diretamente. Trocar de modelo mexe em `config`; trocar de provider mexe em `llm` e na feature.

## 2. Componentes-alvo e estratégia (plano original)

| Alvo | Problema | Estratégia | Resultado esperado |
|---|---|---|---|
| `llm` | concreto, estável (I=0,20), conhece dois SDKs e dois formatos | **Inverter a dependência**: criar `ports.LLMGateway` (Protocol) e um adaptador único `adapters.gateway_client` que fala com o AI Gateway no formato OpenAI. `llm` deixa de existir. | `ports` abstrato e estável (perto de A=1, I=0); adaptador concreto e instável (Ca=1, só o `main`) |
| `config` | concreto e estável com Ca=6, guarda o que é volátil (modelo físico, chave) | **Reduzir Ca**: as features recebem por injeção o que precisam; só o `main` e o adaptador leem `config`. Nomes físicos e chaves dos providers saem para o gateway. | Ca de 6 para 2, sem nome físico nem chave de provider |
| `tickets` | concreto, lê `config` | **Inverter a dependência**: `ports.TicketSource` (Protocol) implementado por `adapters.ticket_file`; o caminho do arquivo é injetado | `report` deixa de conhecer arquivo |
| features (`classification`, `suggestion`, `extraction`, `report`) | dependem de módulos concretos (`llm`, `config`) e levantam `HTTPException` | **Compor em vez de depender de módulo**: cada feature vira uma classe que recebe a porta no construtor; erros de domínio no lugar de `HTTPException` (o `main` traduz para HTTP) | features dependem só de `ports` e `schemas` |
| `schemas` | zona de dor pela fórmula | **Nenhuma mudança de estrutura**. São os tipos de valor do contrato, que o enunciado fixa. Candidato a "estável por natureza" no ADR da métrica | continua em (I=0, A=0), declarado |
| `main` | conhece todas as features concretas | Vira o **ponto de composição**: monta adaptadores e features e é o único que importa o adaptador do gateway | I=1, como deve ser |

Fora do código Python, no mesmo passo: subir o AI Gateway (LiteLLM Proxy) como serviço `gateway`, com capacidades lógicas por feature, e trocar as chaves dos providers no serviço `app` por uma chave do próprio gateway.

## 3. Critério de pronto

A refatoração está pronta (tag `v2-decoupled`) quando, ao mesmo tempo:

1. `pytest tests/characterization` passa sem nenhuma alteração na suíte (`git diff v1-coupled -- tests/characterization/` vazio);
2. nenhum componente está na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5), exceto os declarados no ADR da métrica como estáveis por natureza; o adaptador do gateway e as features não podem estar nessa lista;
3. o código que fala com o gateway está em um único componente, importado só pelo `main`;
4. `grep -rE "gpt-fake|claude-fake" app/` e `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retornam nada, e o serviço `app` não recebe as chaves dos providers;
5. `/admin/calls` mostra os mesmos modelos `large` de antes atendendo cada tarefa (nada de `mini` mudando as saídas fixadas).

## 4. Ordem

1. Piloto em um componente (`llm`, junto da feature que mais o usa de forma simples, `classification`), com medição antes e depois.
2. Revisar este plano com o que o piloto mostrar.
3. Escalar para as outras features com o agente, usando a suíte e a métrica como juízes.
4. Medir, gravar `metrics/results/v2-decoupled.csv` e marcar a tag.

## 5. Piloto: `llm` → `ports.LLMGateway` + `adapters.gateway_client`, só na `classification`

Escopo do piloto: criar a porta e o adaptador do gateway, subir o serviço `gateway` (LiteLLM + Postgres, com a chave virtual da aplicação criada automaticamente) e migrar **apenas** a `classification`. As outras três features continuaram chamando os SDKs dos providers via `llm`. O adaptador lia `config`, como previa o plano original.

Juízes: a suíte de caracterização passou sem alteração (19 testes) e a classificação passou a aparecer no `/admin/calls` como `openai gpt-fake-large classify` vinda do gateway.

Medição antes (v1-coupled) e depois do piloto (`metrics/results/pilot.csv`):

| component | antes: ca / ce / i / a / d | depois: ca / ce / i / a / d | leitura |
|---|---|---|---|
| classification | 1 / 3 / 0.75 / 0.00 / 0.25 | 1 / 2 / 0.67 / 0.00 / 0.33 | deixou de depender de `config` e `llm`; só `ports` e `schemas` |
| llm | 4 / 1 / 0.20 / 0.00 / 0.80 | 3 / 1 / 0.25 / 0.00 / 0.75 | perdeu um dependente, como esperado |
| adapters.gateway_client | (não existia) | 1 / 2 / 0.67 / 0.00 / 0.33 | concreto e instável, importado só pelo `main` |
| ports | (não existia) | 3 / 0 / 0.00 / 0.33 / 0.67 | **zona de dor**: 1 Protocol e 2 exceções concretas |
| config | 6 / 0 / 0.00 / 0.00 / 1.00 | 7 / 0 / 0.00 / 0.00 / 1.00 | **piorou**: o adaptador virou mais um dependente |
| main | 0 / 5 / 1.00 / 0.00 / 0.00 | 0 / 8 / 1.00 / 0.00 / 0.00 | ponto de composição |

## 6. Revisões do plano

### Revisão 1, depois do piloto: `config` deixa de existir como módulo compartilhado

**O que o plano dizia:** reduzir o Ca de `config` (injetar valores nas features, só `main` e adaptador leem `config`).

**O que a medição mostrou:** reduzir Ca não move `config` da zona de dor. Com Ce = 0, I = 0 / (0 + Ca) = 0 para qualquer Ca ≥ 1; e o piloto ainda aumentou o Ca (de 6 para 7), porque o adaptador novo passou a ler `config`. O problema não era só "quantos leem", era existir um módulo concreto, estável e compartilhado guardando valores voláteis.

**O que mudou:** a leitura do ambiente vai para o ponto de composição (`main`), que constrói o adaptador com URL, chave e limite de tokens, e entrega a cada feature o nome lógico da capacidade. O módulo `config` some. Nomes de modelo físico e chaves de provider já saíram para o gateway, então o que sobra para o `main` ler é só endereço, chave do gateway, caminho do arquivo e os nomes lógicos.

### Revisão 2, depois do piloto: `ports` só com abstrações

**O que o plano dizia:** `ports` com as portas e os erros que atravessam a fronteira (`GatewayError`, `ModelOutputError`).

**O que a medição mostrou:** `ports` nasceu na zona de dor (A = 0,33): é o componente mais estável do núcleo (só é importado) e duas das três classes eram exceções concretas. É o Princípio das Abstrações Estáveis apontando o erro: o que todos importam precisa ser abstrato.

**O que mudou:** `ports` fica só com `Protocol`s (`LLMGateway` e, quando o `tickets` migrar, `TicketSource`). Cada erro vai para quem o define e o levanta: a falha do gateway fica no adaptador do gateway (só o `main` a trata, porque só o `main` conhece o adaptador), e cada feature define o seu erro de saída inválida (`InvalidClassification`, `InvalidOrderNumber`) e de entrada inválida (`InvalidPeriod`). O `main` traduz cada um para o mesmo status e a mesma mensagem da v1 (502 e 422).
