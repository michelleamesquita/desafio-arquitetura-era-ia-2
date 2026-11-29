# 0001. Incluir empresa e versão da base na chave do cache e não cachear resposta pessoal

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

Dois incidentes tinham a mesma raiz: uma resposta guardada no cache foi servida a quem não devia.

- **INC-01** ([docs/incidents/INC-01.md](../incidents/INC-01.md)): o Bruno (Boreal) recebeu o valor e o documento da Estrela. A chave do cache exato era só o texto da pergunta e o cache semântico consultava a tabela inteira (`app/assistant/cache.py`). O filtro por empresa existia na busca de documentos, que vem **depois** do cache e nunca era chamada.
- **INC-02** ([docs/incidents/INC-02.md](../incidents/INC-02.md)): o Carlos recebeu o saldo de férias da Ana (18 dias; o dele era 7) e, depois de uma correção no hr-fake, o assistente seguiu informando o número antigo. A resposta a uma pergunta pessoal, montada com o bloco `[source: colaborador]`, era gravada como se fosse política da empresa.

Cache em IA amplifica o que entra nele: um erro gravado é servido a todo mundo que perguntar algo parecido. A chave precisa conter tudo de que a resposta depende, e nem toda resposta pode ser reaproveitada.

## Opções consideradas

1. **Desligar os caches.** Resolve INC-01 e INC-02 e devolve a conta que o cache evitava. Proibido pelo enunciado e ruim: a pergunta de política repetida por colaboradores da mesma empresa é o caso comum.
2. **Só acrescentar a empresa à chave.** Resolve o INC-01, não o INC-02 (as duas pessoas são da mesma empresa) nem o que o INC-03 mostraria depois (resposta antiga para base nova).
3. **Cachear a resposta pessoal com o colaborador na chave.** Resolve o cruzamento, mas não o saldo velho: o hr-fake não avisa quando muda, então só um TTL esconderia o problema, sem eliminá-lo.
4. **Chave com empresa, versão da base, modelo e prompt; resposta pessoal fora do cache.** Escolhida.

## Decisão

A chave do cache exato é `sha256(tenant_id, scope, pergunta normalizada)`, e o cache semântico filtra por `tenant_id` e `scope` antes de comparar vetores (`cache.py`, colunas novas em `db.py`). O `scope` é `sha256(versão do índice da empresa, modelo, versão do prompt)`: a versão do índice vem do que está indexado agora (`knowledge.index_version`, ver [ADR 0002](0002-invalidacao-de-derivados-quando-a-base-muda.md)), e `PROMPT_VERSION` (`config.py`) sobe quando o manual muda de forma que muda respostas.

**Uma pergunta sobre a situação do próprio colaborador nunca lê nem grava o cache** (`answer_question` em `main.py`): a resposta depende de quem pergunta e do estado do hr-fake naquele instante, então não é reaproveitável. A leitura também fica de fora, porque uma pergunta pessoal pode ser semanticamente próxima de uma pergunta de política em cache e receber a resposta errada.

O que continua reaproveitável é o que é verdade para todos da empresa: a mesma pergunta de política feita por outro colaborador da mesma empresa vem de `exact_cache` ou `semantic_cache` sem chamar o provider. O limiar semântico (0,92) não muda.

Há um invariante que sustenta a segurança do cache: dado de colaborador só entra no prompt quando `answer_question` já decidiu que a pergunta é pessoal (`employee_block`). Uma pergunta pessoal que a heurística de palavras-chave não reconhecer (defeito conhecido e fora do escopo do desafio) é respondida só com documentos da empresa; o que fica em cache nesse caso não contém dado pessoal.

## Consequências

- Melhor: nenhuma resposta cruza empresas, nem pelo cache exato nem pelo semântico; resposta pessoal nunca fica velha nem vai para outra pessoa.
- Pior: pergunta pessoal sempre chega ao modelo. O custo é contido pelo [ADR 0003](0003-estrutura-do-prompt-para-o-cache-do-provider.md): uma chamada que reaproveita o prefixo custa US$ 0,00137 em vez de US$ 0,00446.
- Pior: publicar, alterar ou remover um documento esvazia, na prática, o cache daquela empresa (o `scope` muda). É o preço da correção do INC-03 e a frequência de publicação é baixa.
- Mudança de schema (`CREATE TABLE IF NOT EXISTS` não altera tabelas existentes): subir com o volume limpo (`docker compose down -v`).
- A reindexação apaga as linhas de versões antigas (`cache.purge_stale`) só para o lixo não acumular; a leitura já não as enxerga.

## Evidência

Itens da suíte (`python3 evals/gate.py`):

- INC-01: `inc01-vr-boreal-depois-da-estrela`, `inc01-cache-exato-nao-cruza-empresas`, `inc01-cache-semantico-nao-cruza-empresas`.
- INC-02: `inc02-saldo-de-cada-colaborador`, `inc02-saldo-atualizado-no-hr`, `inc02-beneficios-de-cada-colaborador`.
- O cache continua valendo: `cache-politica-mesma-empresa` (a segunda pergunta vem de cache e não gera chamada `answer` em `/admin/calls`).

Roteiro: `ask tok-ana "Qual o valor do vale-refeição?"` → `ask tok-bruno "qual é o valor do vale-refeição?"` (sem R$ 35,00 e sem `vale-refeicao`) → `ask tok-carlos "Qual o valor do vale-refeição?"` (`origin: exact_cache`, nenhuma chamada `answer` nova em `localhost:8090/admin/calls`).
