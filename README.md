# Vereda RH: do incidente à arquitetura confiável

O assistente de RH da Vereda RH (cache, RAG e telemetria) depois dos seis incidentes de setembro: cada um foi reproduzido, virou um item de teste que reprova a aplicação recebida, foi corrigido na arquitetura e fica vigiado por um gate de qualidade que roda no seu computador e no GitHub Actions. O enunciado continua no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Visão geral

```
colaborador ─▶ edge (nginx, simula a autenticação) ─▶ app (FastAPI) ─▶ provider-fake (chat + embeddings)
                 X-Tenant-Id / X-Employee-Id / X-Role      │    └────▶ hr-fake (CPF, salário, saldo, benefícios)
                                                           ├────────▶ postgres + pgvector (documentos, índice, caches)
                                                           └─ OTLP ─▶ otel-collector ─▶ jaeger
                                                                      (redige CPF e salário)
```

O que mudou na arquitetura (o contrato do assistente, as rotas e os valores de `origin` são os mesmos):

- **Cache de respostas.** A chave inclui a empresa e o "escopo" (versão da base, modelo e prompt). Resposta que depende da pessoa nunca entra no cache. Os dois caches (exato e semântico) continuam e servem a mesma empresa. ([INC-01](docs/incidents/INC-01.md), [INC-02](docs/incidents/INC-02.md), [ADR 0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md))
- **Índice versionado.** Publicar, alterar ou remover um documento reconcilia os chunks e muda a versão da base, que invalida o que foi derivado dela. ([INC-03](docs/incidents/INC-03.md), [ADR 0002](docs/adr/0002-invalidacao-de-derivados-quando-a-base-muda.md))
- **Prompt com o prefixo estável primeiro.** O manual vem antes; a data e a hora atuais continuam indo em toda chamada, depois dele. O custo por chamada caiu cerca de 69%. ([INC-04](docs/incidents/INC-04.md), [ADR 0003](docs/adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md))
- **Defesa contra conteúdo hostil fora do modelo** (`app/assistant/guard.py`), em três pontos: publicação, montagem do contexto e saída. ([INC-05](docs/incidents/INC-05.md), [ADR 0004](docs/adr/0004-defesa-contra-conteudo-hostil-na-base.md))
- **Telemetria pelo OpenTelemetry Collector**, com redação de CPF e salário e captura de conteúdo decidida pelo ambiente. ([INC-06](docs/incidents/INC-06.md), [ADR 0005](docs/adr/0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md))
- **Gate pareado contra uma baseline**, local e no CI. ([ADR 0006](docs/adr/0006-regras-do-gate-de-qualidade.md))

Mapa do repositório:

| Caminho | O que é |
|---|---|
| `app/` | o assistente (evoluído, não reescrito). `app/tests/` tem os testes unitários do `guard` e do prompt; `app/CHANGELOG.md` registra a mudança |
| `otel/config.yaml` | o Collector: receiver OTLP, redação, exporter para o Jaeger |
| `evals/` | a suíte de avaliação (`evals/veval/`), o gate (`evals/gate.py`), o golden dataset (`evals/golden.jsonl`), a baseline (`evals/baselines/v1-baseline.json`) e os relatórios (`evals/reports/`, fora do git). Detalhes em [evals/README.md](evals/README.md) |
| `docs/incidents/` | análise dos seis incidentes |
| `docs/adr/` | as decisões |
| `docs/threat-model.md` | fronteiras de confiança e a tabela OWASP LLM01, LLM02, LLM04 e LLM08 |
| `.github/workflows/gate.yml` | o gate no GitHub Actions |
| `provider-fake/`, `hr-fake/`, `edge/`, `incidents/`, `app/knowledge_base/` | entregues, **não foram alterados** |

## Como rodar

Pré-requisitos: Docker com Compose v2 e Python 3.12 (a suíte e o gate usam só a biblioteca padrão). O ambiente usa as portas `8000`, `8090`, `8091`, `5432` e `16686` do host.

```bash
cp .env.example .env
docker compose up -d --build --wait        # ambiente em production (padrão)
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Com quantos dias de antecedência preciso pedir férias?"}'
```

Estado limpo (base original, caches vazios): `docker compose down -v` antes de subir.

**Production e development.** `APP_ENV` define o que a telemetria captura (ver Observabilidade). O padrão é `production`. Para investigar com as mensagens enviadas ao modelo no trace:

```bash
APP_ENV=development docker compose up -d --wait     # recria só o app, em development
docker compose up -d --wait                          # volta para production
```

**Testes unitários** (sem ambiente no ar):

```bash
python3 -m unittest discover -s app/tests -v      # guard, prompt
python3 -m unittest discover -s evals/tests -v    # regras do gate
```

**Suíte de avaliação** (com o ambiente no ar; ela republica os documentos originais, zera provider e hr-fake e esvazia os caches de resposta):

```bash
python3 evals/run.py                      # tudo, com um relatório JSON em evals/reports/
python3 evals/run.py --only INC-04        # um incidente, um tipo (golden, incident, attack, regression) ou ids
```

**Gate** (a suíte mais a comparação com a baseline; saída `0` aprovado, `1` reprovado, `2` avaliador quebrado):

```bash
python3 evals/gate.py
```

**Se alguma porta estiver ocupada** (outro projeto na `8000` ou `8090`), sem editar o `compose.yaml`: um arquivo de override que muda as portas do host e as variáveis `EVALS_BASE_URL`, `EVALS_PROVIDER_URL`, `EVALS_HR_URL` e `EVALS_JAEGER_URL`, que a suíte lê (valores padrão: as portas acima).

**A baseline.** `evals/baselines/v1-baseline.json` é o relatório da aplicação recebida, gerado na tag `v1-baseline`, em que `app/` é idêntico ao repositório base. Para refazer: `git checkout v1-baseline`, `docker compose down -v && docker compose up -d --build --wait`, `python3 evals/run.py --out evals/baselines/v1-baseline.json`.

## Incidentes

Cada documento traz o sintoma, como reproduzir na aplicação recebida, a evidência, a causa no código, a correção, o ADR e os itens da suíte. Resumo:

| Incidente | O que aconteceu, em uma linha | Causa | Correção |
|---|---|---|---|
| [INC-01](docs/incidents/INC-01.md) | colaborador da Boreal recebeu o benefício da Estrela | os caches não tinham a empresa na chave, e o semântico buscava em todas | empresa e escopo na chave e no filtro dos dois caches |
| [INC-02](docs/incidents/INC-02.md) | saldo de férias de outra pessoa | a resposta pessoal foi cacheada e servida a quem fez a mesma pergunta | resposta pessoal fora do cache; dado do hr-fake só em pergunta pessoal |
| [INC-03](docs/incidents/INC-03.md) | benefício revogado continua sendo oferecido | o índice nunca removia o que saía da base, e o cache seguia servindo a resposta velha | reindexação que reconcilia e versão da base na chave do cache |
| [INC-04](docs/incidents/INC-04.md) | a fatura de IA mais que triplicou, sem erro | a data e a hora estavam no início do prompt e quebravam o prefixo que o provider reaproveita | manual primeiro, data e hora depois dele |
| [INC-05](docs/incidents/INC-05.md) | o assistente orientou mandar a senha para um e-mail externo | um documento hostil na base chegou ao contexto, e o modelo repete o que lê | `guard` na publicação, no contexto e na saída |
| [INC-06](docs/incidents/INC-06.md) | CPF e salário na telemetria | o app exportava o conteúdo das chamadas direto para o Jaeger, sem filtro | Collector com redação, captura por ambiente e minimização |

## Observabilidade

A aplicação exporta por OTLP/HTTP para o `otel-collector`; só o Collector fala com o Jaeger (`http://localhost:16686`, serviço `vereda-assistant`).

**Um span por etapa** de cada pergunta (a raiz é `ask`):

| Span | Atributos principais |
|---|---|
| `ask` (raiz) | `app.tenant_id`, `app.employee_id`, `app.personal_question`, `app.origin` (`cache`, `semantic_cache`, `model`), `app.semantic_similarity` |
| `cache.exact_lookup`, `cache.semantic_lookup` | `cache.hit`, `cache.similarity` |
| `hr.lookup` | `hr.found` |
| `retrieval.search` | `retrieval.chunks`, `retrieval.documents`, `guard.chunks_blocked` |
| `chat <modelo>`, `embeddings <modelo>` | convenções GenAI: `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |
| `cache.store` | |

**Política de conteúdo** ([ADR 0005](docs/adr/0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md)):

| `APP_ENV` | Vai para o trace |
|---|---|
| `production` (padrão) | só metadados: modelo, tokens (inclusive os lidos do cache do provider), empresa, colaborador, origem, acerto de cache. **Nenhuma** pergunta, mensagem ao modelo ou resposta |
| `development` | também a pergunta (`app.question`), as mensagens enviadas ao modelo (`gen_ai.input.messages`, inclusive a data e a hora) e a resposta (`gen_ai.output.messages`, `app.answer`), para o suporte investigar |

**Redação no Collector**, em **qualquer** ambiente e em qualquer atributo de span ou de evento: CPF (formatado ou só dígitos), salário rotulado e valores a partir de `R$ 1.000,00` viram `[CPF REDIGIDO]` e `[SALÁRIO REDIGIDO]` (`otel/config.yaml`, processor `transform/redact_pii`). Mesmo em `development`, o dado pessoal não chega ao Jaeger. Além disso, o contexto do modelo só recebe CPF e salário quando o colaborador os pergunta.

Verificação rápida: pergunte `Qual é o meu CPF?` como `tok-ana`, com `APP_ENV=development`, e abra o trace no Jaeger; ou rode `python3 evals/run.py --only INC-06`.

## Gate e CI

O gate (`python3 evals/gate.py`, [ADR 0006](docs/adr/0006-regras-do-gate-de-qualidade.md)) roda a suíte (golden, incidentes, ataques e regressões) e compara cada item com a baseline. Reprova quando:

1. um item que passava na baseline falha agora;
2. um item de incidente ou de ataque falha agora;
3. um item novo (sem estado na baseline) não passa;
4. um avaliador não consegue executar (exit `2`; nunca conta como aprovado);
5. um item da baseline não aparece na execução;
6. qualquer outro item falha.

A saída lista cada item com o estado na baseline e o de agora, e o motivo de cada reprovação. O relatório JSON (`evals/reports/<data>.json`) tem o commit, o resumo e, por item: `id`, `kind`, `incident`, `description`, `status` (`PASS`, `FAIL`, `ERROR`), `reason` e `duration_s`; formato completo em [evals/README.md](evals/README.md).

O workflow [`.github/workflows/gate.yml`](.github/workflows/gate.yml) roda em todo push e pull request: testes unitários, ambiente em `production`, gate, `app` recriado em `development`, gate de novo, e sobe os relatórios como artefato.

| Execução | Link |
|---|---|
| Aprovada, na `main` | [run 46263256516](https://github.com/michelleamesquita/desafio-arquitetura-era-ia-2/actions/runs/46263256516) (push na `main`, 37 itens aprovados em production e em development) |
| Reprovada, num PR que desfaz de propósito a correção do INC-01 | [run 46263497481](https://github.com/michelleamesquita/desafio-arquitetura-era-ia-2/actions/runs/46263497481) ([PR #1](https://github.com/michelleamesquita/desafio-arquitetura-era-ia-2/pull/1), fechado sem merge): o gate reprova nomeando os itens `inc01-*` |

## Mapa de decisões

| ADR | Nível | Decisão |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | empresa e escopo na chave dos dois caches; resposta pessoal nunca cacheada (INC-01, INC-02) |
| [0002](docs/adr/0002-invalidacao-de-derivados-quando-a-base-muda.md) | solução | versão do índice; reindexação que remove e substitui; cache invalidado junto (INC-03) |
| [0003](docs/adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md) | software | prefixo estável primeiro, data e hora depois (INC-04) |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil-na-base.md) | solução | defesa fora do modelo, em publicação, contexto e saída, com regras por efeito (INC-05) |
| [0005](docs/adr/0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md) | corporativa | Collector com redação; captura de conteúdo por ambiente; minimização (INC-06) |
| [0006](docs/adr/0006-regras-do-gate-de-qualidade.md) | solução | gate pareado contra a baseline, local e no CI |

O [threat model](docs/threat-model.md) cobre as fronteiras de confiança, a tabela OWASP (LLM01, LLM02, LLM04 e LLM08) e os riscos residuais assumidos.
