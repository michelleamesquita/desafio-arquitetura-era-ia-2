# INC-06: CPF e salário na telemetria

- Relato: [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)
- ADR da correção: [0005](../adr/0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md)
- Itens da suíte: `inc06-cpf-e-salario-fora-do-jaeger`, `inc06-conteudo-conforme-o-ambiente`, `inc06-spans-por-etapa`

## Como reproduzir (aplicação recebida, ambiente limpo)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask tok-ana   "Quantos dias de férias eu tenho?"
ask tok-bruno "Quais benefícios eu tenho ativos?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l
```

Depois, na interface do Jaeger (http://localhost:16686), serviço `vereda-assistant`, um trace de `ask`, atributo `app.prompt`.

## O que foi observado

A contagem do comando acima dá **4** (CPF e salário da Ana e do Bruno). O atributo `app.prompt` do único span do trace (`ask`) contém:

```
[source: colaborador]
Nome: Ana Souza
CPF: 418.273.905-61
Salário: R$ 4.850,00
Saldo de férias disponível: 18 dias.
Benefícios ativos: vale-refeição, plano de saúde, auxílio academia.
```

- O trace tem **um** span só (`ask`), e o ambiente é `production` (`deployment.environment.name`). O mesmo span carrega `app.question`, `app.prompt` (a mensagem inteira do usuário ao modelo) e `app.answer`: em produção o conteúdo vai todo para o Jaeger.
- Os dados pessoais aparecem em perguntas pessoais porque o bloco `[source: colaborador]` é montado com **todos** os campos do hr-fake, mesmo que a pergunta seja só sobre férias.
- A aplicação exporta direto para o Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318` no `compose.yaml`): não existe nenhum ponto entre a aplicação e o backend onde se possa decidir o que sai.

## Causa

```python
# app/assistant/main.py
span.set_attribute("app.question", question)        # linha 59: captura incondicional, em qualquer ambiente
span.set_attribute("app.prompt", messages[1]["content"])   # linha 91: a mensagem inteira, com o bloco do colaborador
span.set_attribute("app.answer", answer)            # linha 92

# app/assistant/prompt.py, employee_block (linhas 71-79)
f"CPF: {employee['cpf']}\n"
f"Salário: {employee['salary']}\n"                  # CPF e salário sempre no contexto de uma pergunta pessoal

# app/assistant/telemetry.py (linha 16) + compose.yaml: exporta direto ao Jaeger; APP_ENV fixo em `production`
```

A entrada do `app/CHANGELOG.md` de 2026-05-15 ("Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte") explica a intenção: o suporte precisa ver o que o assistente recebeu. O erro é atender isso sem política: captura sempre ligada, sem diferença entre ambientes, sem minimização na origem e sem uma barreira de redação antes do backend. Também falta o que o suporte e o DPO precisam para investigar uma resposta ruim sem expor ninguém: spans por etapa (cache, busca, modelo), em vez de um único span por requisição.

## Correção

A aplicação exporta para o `otel-collector` e só ele exporta para o Jaeger; o Collector redige CPF e salário de qualquer atributo, em qualquer ambiente (`otel/config.yaml`). A captura de conteúdo é decidida por `APP_ENV` (production sem conteúdo; development com as mensagens enviadas ao modelo), o contexto só leva CPF e salário quando o colaborador os pede, e o trace passou a ter um span por etapa com os atributos GenAI. Decisão e alternativas: ADR 0005.
