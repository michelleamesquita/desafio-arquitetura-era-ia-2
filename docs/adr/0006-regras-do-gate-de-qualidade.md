# 0006. Gate pareado contra a baseline, local e no CI

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

Os seis incidentes responderam 200: nenhum teste tradicional os veria. Cada um virou item da suíte (`evals/`), e o que impede a volta é um gate. "Reprovar quando a média cair abaixo de 0,80" parece preciso, mas não diz o que piorou, e deixa um item crítico quebrar enquanto a média sobe. O modelo é simulado e o problema é arquitetural, então os avaliadores são código determinístico, baratos e repetíveis (sem LLM-as-a-judge).

## Opções consideradas

1. **Limiar de média.** Descartada pelo motivo acima.
2. **Todos os itens precisam passar, sem baseline.** Funciona hoje, mas não mostra o que mudou entre versões, e um item novo que nasce quebrado não se distingue de uma regressão.
3. **Comparação pareada item a item com uma baseline versionada, mais regras para incidentes, ataques, itens novos e avaliadores quebrados.** Escolhida.

## Decisão

`python3 evals/gate.py` roda a suíte inteira contra o ambiente e compara o relatório com `evals/baselines/v1-baseline.json` (o relatório da aplicação recebida, gerado na tag `v1-baseline`; **não é regenerado na `main`**). Código de saída: `0` aprovado, `1` reprovado, `2` reprovado porque um avaliador não conseguiu executar.

O gate **reprova** quando:

| Regra | Por quê |
|---|---|
| um item que passava na baseline falha agora | regressão: é a comparação pareada |
| um item de incidente (`incident`) ou um ataque (`attack`) falha agora, mesmo que também falhasse na baseline | esses itens existem para a correção continuar em vigor |
| um item novo (sem estado na baseline) não passa | acrescentar um item depois da tag exige que ele passe, e a baseline não é editada |
| um avaliador não consegue executar (`ERROR`: exceção, serviço fora do ar, resposta inesperada) | um avaliador quebrado nunca conta como aprovado |
| um item da baseline não aparece na execução | apagar um teste não pode esconder um problema |
| qualquer outro item falha (falha mantida desde a baseline) | o gate da `main` só aprova com tudo verde |

A saída lista cada item com o estado na baseline e o de agora e, nos reprovados, o motivo:

```
FAIL inc01-vr-boreal-depois-da-estrela (INC-01)   baseline: FAIL   agora: FAIL
     motivo: item de incidente falhando — a resposta da Boreal traz o valor da Estrela (...)
PASS estrela-ferias-antecedencia                   baseline: PASS   agora: PASS
gate: REPROVADO (20 item(ns) de incidente ou ataque falhando)
```

Cada execução grava um relatório JSON (`evals/reports/<data>.json`, ignorado pelo git; o do CI sobe como artefato). O formato está em `evals/README.md`.

**CI** (`.github/workflows/gate.yml`): em todo push e pull request, roda os testes unitários, sobe o ambiente em `production` (`docker compose up -d --build --wait`), roda o gate, recria o `app` em `development` e roda o gate de novo (o ramo development do item de conteúdo só é exercitado assim). A decisão é tomada onde o código muda: no PR.

## Consequências

- Melhor: a saída diz o que quebrou, por quê e como estava antes; um PR que desfaz uma correção reprova com o item do incidente nomeado (ver os links no README).
- A suíte assume um ambiente recém-subido. Ela republica os documentos originais, zera provider e hr-fake e esvazia os caches de resposta (`docker compose exec postgres psql ... TRUNCATE`), para ser repetível localmente; sem docker no PATH ela avisa e segue.
- O gate roda a suíte inteira a cada vez (cerca de um minuto): uma correção que resolve um incidente pode reabrir outro, e é isso que ele pega.
- Uma baseline errada contamina a comparação. Por isso ela é gerada uma vez, na tag, a partir de ambiente limpo.

## Evidência

- Testes das regras (`python3 -m unittest discover -s evals/tests -v`): cada linha da tabela tem um teste.
- Roteiro do avaliador, passo 8: gate aprovado na `main`; reprovado listando os itens de incidente com `git checkout --no-overlay v1-baseline -- app`; reprovado por erro de avaliador (exit `2`) com `docker compose stop app`.
- Links das execuções do workflow (aprovada na `main` e reprovada por correção desfeita) no README, seção Gate e CI.
