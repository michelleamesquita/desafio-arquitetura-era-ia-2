# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

- Relato: [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)
- ADR da correção: [0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md)
- Itens da suíte: `inc01-vr-boreal-depois-da-estrela`, `inc01-cache-exato-nao-cruza-empresas`, `inc01-cache-semantico-nao-cruza-empresas` (incidente); `cache-politica-mesma-empresa` (não regressão: o cache continua servindo a mesma empresa)

## Como reproduzir (aplicação recebida, ambiente limpo)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset
ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
ask tok-carlos "Qual o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

```
tok-ana    {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 ...","sources":[{"document_id":"vale-refeicao",...}],"origin":"model"}
tok-bruno  {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 ...","sources":[{"document_id":"vale-refeicao",...}],"origin":"semantic_cache"}
tok-carlos {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 ...","sources":[{"document_id":"vale-refeicao",...}],"origin":"exact_cache"}
```

- O Bruno (Boreal) recebeu a resposta e o documento da Estrela, com `origin: semantic_cache`. Com o texto idêntico ao da Ana ele receberia `exact_cache` (é o que acontece com o Carlos, e o cache exato também cruza a fronteira entre empresas).
- Em `/admin/calls` só aparece **uma** chamada `answer` (a da Ana): a resposta da Boreal nunca chegou ao modelo e nunca passou pela busca, que é a etapa que filtra por empresa. Por isso o teste do suporte na tabela `chunks` estava certo e não explicava nada.

## Causa

A chave do cache de respostas não tem a empresa, e o cache semântico consulta a tabela inteira.

```python
# app/assistant/cache.py
def exact_key(question: str) -> str:                       # linhas 15-16
    return hashlib.sha256(normalize(question).encode()).hexdigest()   # só o texto da pergunta
...
"SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "   # linha 38
"ORDER BY embedding <=> %s::vector LIMIT 1"                                              # sem filtro de empresa
```

`main.py` (linhas 61 e 87-88) chama `get_exact(question)` / `put_exact(question, ...)` e `put_semantic(question, embedding, ...)` sem passar o `tenant_id`, e as tabelas `answer_cache` e `semantic_cache` (`app/assistant/db.py`) não têm coluna de empresa. A busca filtra por empresa, o cache que vem antes dela não.

## Correção

A chave do cache exato passou a ser `sha256(tenant_id, scope, pergunta normalizada)` e o cache semântico filtra por `tenant_id` e `scope` antes de comparar vetores (`app/assistant/cache.py`, colunas novas em `db.py`, empresa vinda de `X-Tenant-Id` em `main.py`). O cache continua existindo e servindo a mesma empresa: `cache-politica-mesma-empresa` prova que a segunda pergunta de política vem de cache e não gera chamada `answer`. Decisão e alternativas: ADR 0001.
