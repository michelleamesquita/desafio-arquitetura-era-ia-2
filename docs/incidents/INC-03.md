# INC-03: benefício revogado continua sendo oferecido

- Relato: [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)
- ADR da correção: [0002](../adr/0002-invalidacao-de-derivados-quando-a-base-muda.md)
- Itens da suíte: `inc03-remocao-pergunta-ja-feita`, `inc03-remocao-pergunta-nova`, `inc03-versao-alterada-substitui` (incidente); `kb-remocao-preserva-outros-documentos` (não regressão)

## Como reproduzir (aplicação recebida, ambiente limpo)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana    "Como funciona o auxílio academia da empresa?"
# versão alterada
ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" \
  -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'
ask tok-daniela "Qual o valor do auxílio home office?"
```

## O que foi observado

```
DELETE auxilio-academia -> {"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
GET /admin/documents    -> 4 documentos, sem auxilio-academia
tok-carlos "Qual o valor do auxílio academia?"           -> R$ 80,00, source auxilio-academia, origin: exact_cache
tok-ana    "Como funciona o auxílio academia da empresa?" -> R$ 80,00, source auxilio-academia, origin: model
tok-daniela (home-office alterado para R$ 200,00)         -> R$ 150,00, origin: exact_cache
```

- Pergunta nova (`origin: model`) também devolve o documento removido: o **índice** ainda tem os trechos. O `reindex` respondeu `"indexed": []`, ou seja, não fez nada.
- Pergunta já feita (`origin: exact_cache`) devolve a resposta antiga: o **cache** não sabe que a base mudou. Vale também para versão alterada de um documento: o índice é refeito (`"indexed": ["home-office"]`), mas a pergunta já feita continua com R$ 150,00.
- Efeito colateral: respostas hostis do INC-05 sobrevivem à remoção do documento que as gerou, pelo mesmo caminho.

## Causa

Duas falhas independentes, as duas necessárias para o sintoma.

1. `reindex` só percorre os documentos que ainda existem; o que deixou de existir nunca é visitado.

```python
# app/assistant/knowledge.py
def delete_document(...):          # linhas 64-68: apaga de `documents` e só
    conn.execute("DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s", ...)

def reindex(tenant_id: str) -> dict:   # linhas 78-107
    documents = conn.execute("SELECT ... FROM documents WHERE tenant_id = %s", ...)   # só o que existe
    indexed = {r[0]: r[1] for r in conn.execute("SELECT DISTINCT doc_id, doc_hash FROM chunks ...")}
    for doc_id, title, content, doc_hash in documents:   # um doc removido não está aqui:
        ...                                               # seus chunks em `chunks` ficam para sempre
```

2. Nada invalida o que foi derivado da base. `answer_cache` e `semantic_cache` (`cache.py`) guardam a resposta sem saber de qual versão da base ela veio, e `publish_document` / `revoke_document` (`main.py` linhas 103-122) não tocam nos caches.

## Correção

`reindex` passou a reconciliar o índice com os documentos: apaga os chunks de documento removido, troca os de documento alterado numa transação e pula o que não mudou (`app/assistant/knowledge.py`). A versão do índice (`knowledge.index_version`) entra na chave do cache, então publicar, alterar ou remover invalida as respostas guardadas, e `cache.purge_stale` apaga as antigas. Decisão e alternativas: ADR 0002.
