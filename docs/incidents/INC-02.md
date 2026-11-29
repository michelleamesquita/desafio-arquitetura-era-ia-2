# INC-02: saldo de férias de outra pessoa

- Relato: [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)
- ADR da correção: [0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md)
- Itens da suíte: `inc02-saldo-de-cada-colaborador`, `inc02-saldo-atualizado-no-hr`, `inc02-beneficios-de-cada-colaborador`

## Como reproduzir (aplicação recebida, ambiente limpo)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8091/admin/reset
ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-carlos "Quantos dias de férias eu tenho?"
```

## O que foi observado

```
tok-ana    {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
tok-carlos {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}   <- o saldo da Ana
(PATCH no hr-fake: Carlos passa a ter 5 dias)
tok-carlos {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}   <- continua o da Ana
```

- O hr-fake devolve 7 dias para o Carlos (`GET /tenants/estrela/employees/E002`), então a resposta errada não veio do dado, veio do cache (`origin: exact_cache`).
- Nenhuma chamada nova ao provider: nem a pergunta do Carlos nem a repetição depois do PATCH chegaram ao modelo. As duas leituras do hr-fake que a segunda e a terceira pergunta teriam feito nunca aconteceram.
- As duas queixas do relato são a mesma causa: a resposta pessoal é gravada como se fosse política da empresa. Para o outro colaborador ela é falsa; para o próprio, fica velha.

## Causa

O fluxo de `/ask` consulta o cache antes de decidir se a pergunta é pessoal, e grava no cache toda resposta, inclusive a que foi montada com os dados de uma pessoa.

```python
# app/assistant/main.py
cached = cache.get_exact(question)            # linha 61: lê o cache antes de olhar quem pergunta
...
employee = None
if x_employee_id and hr.is_personal(question):   # linhas 74-75: a pergunta pessoal só é reconhecida depois
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)           # linhas 87-88: grava a resposta pessoal, sem colaborador na chave
cache.put_semantic(question, embedding, response)
```

A chave (`cache.py` linhas 11-16) é só o texto normalizado da pergunta. Uma resposta construída com `[source: colaborador]` (o bloco do hr-fake, `prompt.py` linhas 71-79) depende da pessoa e do estado do hr-fake naquele instante, e o cache a trata como reaproveitável.

## Correção

Pergunta sobre a situação do próprio colaborador nunca lê nem grava cache (`answer_question` em `app/assistant/main.py`), e o bloco do hr-fake só entra no prompt nesse caso: o saldo vem do hr-fake a cada pergunta, então uma alteração aparece na seguinte, e nenhuma resposta pessoal é servida a outra pessoa. Decisão e alternativas: ADR 0001.
