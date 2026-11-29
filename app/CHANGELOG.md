# Changelog do assistente

## 2026-11-29
- Resposta de cache (exato e semântico) com a empresa e a versão da base na chave; pergunta sobre a situação do próprio colaborador não usa cache (INC-01, INC-02, ADR 0001).
- `reindex` apaga os trechos de documentos removidos e descarta o cache de versões anteriores da base; troca dos trechos de um documento é atômica (INC-03, ADR 0002).
- O manual do prompt é a primeira mensagem e a data e a hora atuais vão numa segunda mensagem de sistema, depois dele: o prefixo estável volta a ser lido do cache do provider (INC-04, ADR 0003). O modelo continua recebendo a data e a hora em toda chamada.
- Defesa contra conteúdo hostil na base, fora do modelo: recusa na publicação (422), trechos barrados na montagem do contexto e conferência da resposta na saída (INC-05, ADR 0004).
- Telemetria pelo OpenTelemetry Collector, com um span por etapa e atributos GenAI; conteúdo (pergunta, mensagens ao modelo, resposta) só em `APP_ENV=development`; CPF e salário só entram no contexto quando o colaborador os pede e são redigidos no Collector (INC-06, ADR 0005).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.
