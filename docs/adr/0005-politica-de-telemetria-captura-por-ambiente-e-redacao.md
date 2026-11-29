# 0005. Telemetria pelo Collector: captura de conteúdo por ambiente e redação de CPF e salário

- Status: aceita
- Data: 2026-11-29
- Nível: corporativa

## Contexto

**INC-06** ([docs/incidents/INC-06.md](../incidents/INC-06.md)): a auditoria do DPO achou CPF e salário de colaboradores nos traces do Jaeger de produção, onde todo o time de engenharia tem acesso e os traces ficam por semanas. O suporte, por outro lado, precisa ver o que o assistente recebeu para investigar reclamações (a entrada de 2026-05-15 do `app/CHANGELOG.md` existe por isso). As duas coisas têm de ser verdade ao mesmo tempo.

Na aplicação recebida: um único span por requisição (`ask`) carregando `app.question`, `app.prompt` (a mensagem inteira do usuário ao modelo, com o bloco do colaborador: nome, CPF, salário, saldo e benefícios) e `app.answer`, em qualquer ambiente, exportado direto da aplicação para o Jaeger, com `APP_ENV` fixo em `production` no `compose.yaml`. Não havia nenhum ponto entre a aplicação e o backend onde decidir o que sai, nem spans por etapa para localizar onde uma resposta ruim nasceu.

A decisão é corporativa porque a mesma política vale para qualquer sistema da plataforma que fale com um LLM: o que o time de engenharia vê, o que o DPO aceita e quem decide.

## Opções consideradas

1. **Parar de capturar conteúdo.** Resolve o DPO e tira do suporte a única forma de ver o que o modelo recebeu.
2. **Capturar sempre e redigir só na aplicação.** A redação depende de cada desenvolvedor lembrar dela em cada atributo novo; um `set_attribute` esquecido volta a expor.
3. **Redigir só no Collector.** Protege contra esquecimento, mas deixa o conteúdo ir a produção sem necessidade.
4. **Política em camadas: captura decidida pelo ambiente (uma configuração só), minimização na origem e redação no Collector.** Escolhida.

## Decisão

**Topologia.** A aplicação exporta OTLP/HTTP para o serviço `otel-collector` (`compose.yaml`, configuração em `otel/config.yaml`); só o Collector exporta para o Jaeger, que continua o backend de traces. O nome do serviço segue `vereda-assistant`. O Collector é o único serviço acrescentado ao compose.

**Spans por etapa** (`main.py`, `llm.py`): `ask` (raiz, com `app.tenant_id`, `app.employee_id`, `app.personal_question` e `app.origin`, inclusive quando a resposta vem de cache), `cache.exact_lookup`, `embeddings text-embedding-fake`, `cache.semantic_lookup`, `hr.lookup` (só em pergunta pessoal), `retrieval.search` (com `retrieval.documents` e `guard.chunks_blocked`), `chat gpt-fake-large` e `cache.store`. O span da chamada ao modelo segue as GenAI semantic conventions: `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` e `gen_ai.usage.cache_read.input_tokens`.

**Captura de conteúdo, decidida pelo ambiente** (`APP_ENV`, a única configuração; `config.CAPTURE_CONTENT`; `telemetry.record_content`):

| Ambiente | O que vai ao trace |
|---|---|
| `production` (padrão e qualquer valor desconhecido) | nenhum conteúdo: nem a pergunta, nem as mensagens enviadas ao modelo, nem a resposta. Ficam metadados: empresa, origem, tokens, nomes das etapas |
| `development` | `gen_ai.input.messages` (as mensagens `system` e `user` enviadas ao modelo, com a data e a hora atuais), `gen_ai.output.messages`, `app.question` e `app.answer` |

O `compose.yaml` lê `APP_ENV: ${APP_ENV:-production}`; como `environment:` vence `env_file:`, o valor vem da variável do shell ou do `.env`.

**Minimização na origem** (`prompt.employee_block`): o hr-fake entrega CPF e salário, mas o contexto só os recebe quando o próprio colaborador pergunta por eles. Perguntas sobre férias e benefícios (o uso normal) não carregam nenhum dos dois, para o modelo nem para o trace.

**Redação no Collector, em qualquer ambiente** (`processor transform/redact_pii`, OTTL `replace_all_patterns` sobre `attributes` de spans e de eventos): CPF formatado e CPF só com dígitos viram `[CPF REDIGIDO]`; "Salário: R$ ..." vira `Salário: [SALÁRIO REDIGIDO]`; qualquer valor em reais a partir de 1.000,00 vira `[VALOR REDIGIDO]` (a faixa de remuneração; benefícios abaixo disso continuam legíveis). A aplicação decide o que capturar; o Collector é a última barreira e protege inclusive do que alguém capturar por engano amanhã, ou do CPF que o próprio colaborador digitar na pergunta.

## Consequências

- Melhor: em production o suporte vê o caminho (qual etapa, quantos tokens, quanto veio do cache do provider) sem ver conteúdo; em development vê tudo o que o modelo recebeu, e CPF e salário nunca chegam ao Jaeger em nenhum dos dois.
- Pior: investigar uma resposta ruim em produção exige reproduzir em development, ou usar os metadados.
- Pior: a redação por regex só pega os formatos que conhece. Mitigação: a minimização reduz o que existe para vazar; limitação declarada em [docs/threat-model.md](../threat-model.md).
- A troca de ambiente é um recreate do serviço `app` (`APP_ENV=development docker compose up -d --wait`); volta para production com `docker compose up -d --wait`.
- O Collector é um novo ponto de falha da telemetria. Se cair, a aplicação segue respondendo (o exportador perde os spans), e o `--wait` do compose falha na subida se a configuração estiver errada.

## Evidência

- Itens: `inc06-cpf-e-salario-fora-do-jaeger` (CPF e salário dos quatro colaboradores, nos dois ambientes), `inc06-conteudo-conforme-o-ambiente` (production: nem pergunta, nem mensagens, nem resposta; development: mensagens com data e hora), `inc06-spans-por-etapa` (spans por etapa, raiz com empresa e origem, atributos GenAI).
- Roteiro: `curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l` dá 0 em production e em development.
- Redação funcionando: em development, `ask tok-ana "Qual é o meu CPF e o meu salário?"` faz a aplicação enviar CPF e salário ao Collector (a pergunta os pede), e no Jaeger o atributo `gen_ai.input.messages` mostra `CPF: [CPF REDIGIDO]` e `Salário: [SALÁRIO REDIGIDO]`.
- A redação no Collector não depende de `app/`: na rodada do gate com o `app/` da `v1-baseline`, o item de CPF e salário passa.
