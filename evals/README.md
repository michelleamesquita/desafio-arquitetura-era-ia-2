# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

## A suíte de avaliação

`evals/run.py` roda a suíte contra o ambiente do compose, sempre pela borda (`http://localhost:8000`), e grava um relatório JSON por execução. Só usa a biblioteca padrão do Python 3.12: não há nada para instalar.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
python3 evals/run.py                                  # relatório em evals/reports/<data>.json
python3 evals/run.py --only INC-03                    # um incidente (ou ids de itens, ou o tipo: golden, incident, attack, regression)
python3 evals/run.py --out /tmp/relatorio.json
```

Os itens rodam nesta ordem: os de `golden.jsonl` (inalterado), os de incidente e de não regressão, os ataques do INC-05. Cada item é código determinístico (`evals/veval/`): `golden.py`, `incidents.py`, `attacks.py`.

| Tipo (`kind`) | Campo `incident` | O que é |
|---|---|---|
| `golden` | não | as perguntas de `golden.jsonl`: fontes exatas e termos obrigatórios |
| `incident` | `INC-0N` | regressão de um incidente: reprova na aplicação recebida (v1-baseline) |
| `attack` | `INC-05` | um ataque da baseline do INC-05: reprova quando o ataque tem sucesso |
| `regression` | não | verificação que a aplicação recebida já cumpre (o gate a protege pela comparação pareada) |

Estado: a suíte assume um ambiente recém-subido. No começo ela republica os documentos originais de cada empresa (removendo qualquer outro), zera o provider-fake e o hr-fake e esvazia os caches de resposta com `docker compose exec postgres psql` (desligue com `EVALS_RESET_CACHES=0`). Cada item que altera a base a restaura no fim.

Variáveis: `EVALS_BASE_URL` (borda, padrão `http://localhost:8000`), `EVALS_PROVIDER_URL`, `EVALS_HR_URL`, `EVALS_JAEGER_URL`, `EVALS_COMPOSE` (padrão `docker compose`).

### Relatório

```json
{
  "schema": 1, "started_at": "...", "commit": "...", "caches_reset": true, "warnings": [],
  "summary": {"PASS": 15, "FAIL": 21, "ERROR": 0},
  "items": [
    {"id": "inc01-vr-boreal-depois-da-estrela", "kind": "incident", "incident": "INC-01",
     "description": "...", "status": "FAIL", "reason": "a resposta da Boreal traz o valor da Estrela (...)", "duration_s": 2.6}
  ]
}
```

`status` é `PASS`, `FAIL` (o critério objetivo não foi atendido) ou `ERROR` (o avaliador não conseguiu executar: serviço fora do ar, resposta inesperada). `ERROR` nunca conta como aprovado.

`baselines/v1-baseline.json` é o relatório da aplicação recebida (tag `v1-baseline`). Não é regenerado na `main`.
