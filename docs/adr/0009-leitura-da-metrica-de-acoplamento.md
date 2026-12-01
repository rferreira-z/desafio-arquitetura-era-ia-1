# 0009. Ler a Main Sequence com critério e declarar `schemas` como estável por natureza

- Status: aceita
- Data: 2026-12-01
- Nível: software

## Contexto

A refatoração usa a régua fixa do requisito 3 (Ca, Ce, I, A, D por módulo de `app/helpdesk/`) como critério de pronto: nenhum componente na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5) na main. A fórmula tem um ponto cego conhecido: todo componente concreto que não importa nenhum outro (Ce = 0) e é importado por alguém tem I = 0 e cai na zona de dor, mesmo que nunca mude.

Medições (`metrics/results/*.csv`, gráficos `*.png`):

| Componente | v1-coupled (Ca/Ce/I/A/D) | v2-decoupled | main |
|---|---|---|---|
| config | 6/0/0.00/0.00/**1.00** | removido | removido |
| llm | 4/1/0.20/0.00/**0.80** | removido | removido |
| schemas | 5/0/0.00/0.00/**1.00** | 7/0/0.00/0.00/**1.00** | 8/0/0.00/0.00/**1.00** |
| tickets → adapters.ticket_file | 1/1/0.50/0.00/0.50 | 1/2/0.67/0.00/0.33 | 1/2/0.67/0.00/0.33 |
| ports | — | 6/1/0.14/1.00/0.14 | 6/1/0.14/1.00/0.14 |
| adapters.gateway_client | — | 1/1/0.50/0.00/0.50 | 1/1/0.50/0.00/0.50 |
| classification, extraction, suggestion, report | I 0.75–0.80, D 0.20–0.25 | I 0.67, D 0.33 | I 0.67, D 0.33 |
| jobs | — | — | 1/1/0.50/0.00/0.50 |
| main | 0/5/1.00/0.00/0.00 | 0/7/1.00/0.00/0.00 | 0/8/1.00/0.00/0.00 |

## Opções consideradas

1. Seguir a fórmula às cegas: inventar dependências ou abstrações em `schemas` para tirá-lo da zona (ex.: um `Protocol` sem uso, ou importar algo só para ter Ce > 0).
2. Mudar a régua para ignorar módulos sem dependências.
3. Manter a régua e declarar, com justificativa, os componentes concretos que estão na zona por natureza, sem nunca incluir o adaptador do gateway nem as features.

## Decisão

Opção 3. A opção 1 é desenhar o código para a fórmula, e a 2 invalida a comparação entre as versões.

**Exceção declarada: `schemas` é estável por natureza.** Contém só tipos de valor do contrato do helpdesk (entradas e saídas das quatro features, `Ticket` e `JobStatus`), modelos pydantic sem comportamento. O enunciado fixa esse contrato ("as quatro features são fixas no que recebem e no resultado que produzem"). Ele é estável porque o domínio é estável, não porque esteja acoplado a algo volátil: nenhum nome de modelo, chave, URL ou SDK passa por ele. Ser muito importado (Ca = 8) é o esperado de um vocabulário comum.

**Não são exceções** (e não precisam ser):

- `adapters.gateway_client` (o único componente que chama o gateway) está em I = 0,50: na fronteira, mas fora da zona, porque I não é menor que 0,5. É concreto e só o ponto de composição o importa (Ca = 1). Não foi criada nenhuma dependência para empurrá-lo para a direita.
- `jobs` está no mesmo ponto pelo mesmo motivo: concreto, importado só pelo `main`, depende só de `schemas` (`JobStatus`).
- As features ficam em I = 0,67, D = 0,33: dependem só de `ports` (abstrato) e de `schemas`.

## Leitura do que mudou e por quê

- **Saíram da zona de dor `config` e `llm`, os dois de verdade problemáticos.** Eles guardavam o que mais muda (modelo físico, chave, SDK, formato de provider) nos componentes mais estáveis. Não foram "consertados", foram dissolvidos: modelo, chave e formato foram para o gateway (ADRs 0002 e 0003); a leitura do ambiente foi para o ponto de composição (revisão 1 do plano).
- **`ports` nasceu perto do canto ideal** (A = 1, I = 0,14, D = 0,14): o que as features importam agora é abstração. No piloto, `ports` tinha nascido na zona de dor (A = 0,33) por carregar exceções concretas; a métrica apontou e a revisão 2 do plano moveu cada erro para quem o levanta.
- **As features andaram para a direita e ficaram mais perto da sequência principal** (D de 0,25 para 0,33 em valor, mas com Ce trocado: antes dependiam de `config` e `llm` concretos; agora de `ports` e `schemas`). O D isolado não melhora, e é aqui que a métrica precisa de leitura: o que melhorou foi *de quem* elas dependem.
- **main** continua em (I = 1, A = 0), o lugar certo para o ponto de composição.

## Consequências

- O critério de pronto da main é verificável: só `schemas` na zona de dor, declarado aqui.
- Se aparecer um novo componente concreto com Ce = 0, ele precisa ser justificado aqui ou ter a estrutura revista. Nunca recebe import artificial.

## Evidência

- `uv run metrics/coupling.py app/helpdesk main` reproduz `metrics/results/main.csv`.
- `git worktree add ../v1 v1-coupled && uv run metrics/coupling.py ../v1/app/helpdesk v1-coupled` reproduz `metrics/results/v1-coupled.csv` (o mesmo para a `v2-decoupled`).
- Em `metrics/results/main.csv`, o único componente com A < 0,5, I < 0,5 e D ≥ 0,5 é `schemas`.
