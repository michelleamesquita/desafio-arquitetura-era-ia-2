# 0003. Estruturar o prompt com o prefixo estável primeiro e a data e a hora depois

- Status: aceita
- Data: 2026-11-29
- Nível: software

## Contexto

**INC-04** ([docs/incidents/INC-04.md](../incidents/INC-04.md)): a fatura triplicou (US$ 1,59 por dia antes de 12/08, US$ 5,43 depois) com o mesmo volume de chamadas e sem erro. A entrada de 12/08 do `app/CHANGELOG.md` colocou `Data e hora atual: <timestamp com microssegundos>` na primeira linha do system prompt, antes do manual de cerca de 5,7 mil caracteres (cerca de 1.440 tokens) que nunca muda.

O cache de prompt do provider é por prefixo: ele compara a entrada serializada com a das chamadas dos últimos 5 minutos e só aproveita o prefixo em comum se tiver pelo menos 1.024 tokens (em blocos de 128, a 10% do preço). Um caractere diferente no começo zera tudo dali em diante. Medido na aplicação recebida: duas chamadas `answer` seguidas de cerca de 1.640 tokens, `cached_tokens: 0` nas duas.

A feature de 12/08 tem valor (responder perguntas que dependem do dia) e precisa continuar: o modelo recebe a data e a hora atuais em toda chamada.

## Opções consideradas

1. **Remover a data e a hora.** Desfaz a feature. Proibido.
2. **Reduzir a precisão (por hora ou por dia).** Reduz o estrago, mas o prefixo continua quebrando a cada virada e a data segue na frente.
3. **Mover o que muda para o fim da entrada.** O manual vem primeiro e igual; a data e a hora vêm depois dele. Escolhida.
4. **Cachear a resposta inteira por período.** É o papel do cache de respostas, que não ajuda aqui: o INC-04 é sobre as chamadas que **chegam** ao modelo.

## Decisão

`build_messages` (`prompt.py`) monta, nesta ordem: (1) `system` com o `MANUAL`, idêntico em toda chamada; (2) `system` com `Data e hora atual: <iso, em segundos>`; (3) `user` com `TASK`, `QUESTION`, `EMPRESA` e o contexto (o que varia por pergunta). Tudo o que é estável vem antes de tudo o que varia, e o manual sozinho já passa dos 1.024 tokens, então o prefixo é aproveitado mesmo quando a pergunta e a data mudam e **entre empresas** (o manual não contém nada da empresa).

Regra para quem mexer no prompt: o que é igual em toda chamada vai primeiro; o que depende do momento, da empresa ou da pergunta vai depois. Se o manual mudar de forma que mude respostas, `PROMPT_VERSION` sobe ([ADR 0001](0001-chave-e-politica-do-cache-de-respostas.md)).

## Consequências

- Medido depois da correção: a segunda chamada `answer` tem 1.651 tokens de entrada e `cached_tokens: 1408` (11 blocos de 128). O custo da chamada vai de US$ 0,00446 para US$ 0,00137 (cerca de 69% menos). A primeira chamada de cada janela de 5 minutos continua cheia.
- O modelo continua recebendo data e hora em toda chamada; em `development` o trace mostra as mensagens enviadas com o timestamp ([ADR 0005](0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md)).
- Fragilidade que passa a ser vigiada: `gen_ai.usage.cache_read.input_tokens` no span da chamada ao modelo mostra o aproveitamento em produção; se cair a zero de novo, o prefixo quebrou. Um teste unitário (`app/tests/test_prompt.py`) garante a ordem das mensagens e o tamanho mínimo do manual.

## Evidência

- Itens: `inc04-prefixo-reaproveitado-na-empresa` e `inc04-prefixo-reaproveitado-entre-empresas` (a segunda chamada `answer` em `/admin/calls` com `cached_tokens >= 1024`).
- Roteiro: `POST localhost:8090/admin/reset`, duas perguntas a `tok-daniela` que chegam ao modelo, `curl "localhost:8090/admin/calls?last=10"`.
- Data e hora: `APP_ENV=development docker compose up -d --wait`, uma pergunta, e no Jaeger o atributo `gen_ai.input.messages` do span `chat gpt-fake-large` traz `Data e hora atual: ...` (item `inc06-conteudo-conforme-o-ambiente`, ramo development).
