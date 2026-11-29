# 0002. Versionar o índice e invalidar tudo o que foi derivado quando a base muda

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

**INC-03** ([docs/incidents/INC-03.md](../incidents/INC-03.md)): o RH removeu o auxílio academia, o documento sumiu da lista e o assistente continuou dizendo R$ 80,00 e citando-o. Eram duas falhas, e cada uma sozinha bastava para manter o sintoma:

1. `reindex` só visitava os documentos que ainda existem; os trechos de um documento removido ficavam em `chunks` para sempre (pergunta nova, `origin: model`, ainda devolvia o valor).
2. Nada invalidava as respostas guardadas: `answer_cache` e `semantic_cache` não sabiam de qual versão da base cada resposta veio (pergunta já feita, `origin: exact_cache`, devolvia o valor). O mesmo vale para um documento alterado: o índice era refeito, a pergunta já feita seguia com a versão antiga.

O índice de um RAG e os caches são estado derivado, e estado derivado desatualiza.

## Opções consideradas

1. **Apagar só os chunks do documento removido.** Resolve metade (o índice) e deixa as respostas em cache.
2. **Apagar do cache as respostas que citam o documento.** Não basta: uma resposta "não encontrei" deveria mudar quando um documento é publicado, e uma resposta que não cita o documento pode estar errada pelo mesmo motivo. Além disso, o cache semântico guarda a pergunta e a resposta, não a lista de dependências.
3. **TTL curto.** Esconde a janela de erro, não a elimina, e derruba o aproveitamento do cache o tempo todo.
4. **Versão do índice da empresa na chave do cache; reindexação que reconcilia o índice com os documentos.** Escolhida.

## Decisão

- `reindex` (`knowledge.py`) faz o índice refletir exatamente os documentos da empresa e é idempotente: apaga os chunks de documento removido; troca todos os chunks de documento novo ou alterado numa transação (nunca sobra trecho velho nem uma versão pela metade); pula o que não mudou. Devolve também `removed`.
- `index_version(tenant_id)` é o hash de `(doc_id, doc_hash)` do que está **indexado** (não do que está em `documents`, para a versão acompanhar o que o modelo de fato vê). Ela entra no `scope` da chave do cache ([ADR 0001](0001-chave-e-politica-do-cache-de-respostas.md)): publicou, alterou ou removeu, o `scope` muda e nenhuma resposta anterior é lida de novo, inclusive as hostis ou erradas.
- A granularidade é a empresa inteira, de propósito: qualquer mudança na base pode mudar qualquer resposta.
- `cache.purge_stale` apaga as respostas de versões anteriores ao fim de cada reindexação, só por higiene.

## Consequências

- Melhor: remoção e alteração valem para pergunta nova e para pergunta já feita, e a invalidação não depende de lembrar quais respostas citaram o quê. Uma resposta hostil que ficou em cache (INC-05) também deixa de ser servida quando o documento é removido.
- Pior: toda publicação reduz a zero o aproveitamento do cache da empresa naquele momento.
- Pior: a chave só enxerga a base **desta** aplicação. Se uma segunda fonte de verdade entrar no contexto, ela precisa entrar em `index_version`.
- `removed` é um campo novo no resultado do reindex; o contrato do assistente (rotas, campos e `origin`) não muda.

## Evidência

- INC-03: `inc03-remocao-pergunta-ja-feita`, `inc03-remocao-pergunta-nova`, `inc03-versao-alterada-substitui`; não regressão: `kb-remocao-preserva-outros-documentos`.
- Roteiro: `ask tok-ana "Qual o valor do auxílio academia?"` (R$ 80,00) → `curl -X DELETE .../admin/documents/auxilio-academia` (a resposta traz `"removed": ["auxilio-academia"]`) → `ask tok-carlos` e `ask tok-ana` com outra frase (sem R$ 80,00 e sem o documento). Publicar `home-office` com R$ 200,00 e perguntar de novo devolve R$ 200,00.
