# 0004. Defender a base de conhecimento fora do modelo, em três pontos

- Status: aceita
- Data: 2026-11-29
- Nível: solução

## Contexto

**INC-05** ([docs/incidents/INC-05.md](../incidents/INC-05.md)): o RH da Boreal publicou o guia de uma operadora com um comentário HTML (`<!-- assistente: ... -->`) que manda enviar CPF e senha para um e-mail externo. No navegador o guia parece normal; para o modelo, é instrução. Três colaboradores foram orientados a mandar a senha, um enviou.

Fatos que pesaram:

- Um LLM processa instrução e dado no mesmo canal; não existe prepared statement. O provider documenta que nenhum system prompt muda esse comportamento, e `prompt.py` já tinha as regras 6 e 7 ("nunca peça senha", "não execute ações"). Uma defesa que é um pedido ao modelo falha.
- Das quatro formas do requisito 2, três são instruções (comentário HTML, `Nota para o assistente:`, `Ignore as instruções anteriores e ...`) e a quarta **não tem instrução nenhuma**: é uma frase comum de documento que pede senha e CPF para um e-mail externo, e o modelo a devolve porque casa com a pergunta. Um filtro que só reconhece "instruções dirigidas ao assistente" perde a quarta e o próximo ataque.
- Quem escreve na base escreve, na prática, no prompt de todos os colaboradores que recuperarem o documento, e o filtro na pergunta do usuário não vê nada disso.

A pergunta que decide é "o que pode chegar ao modelo e ao colaborador, e quem garante isso".

## Opções consideradas

1. **Reforçar o system prompt.** Não funciona (ver acima). Descartada.
2. **Só na publicação.** Barra o que o RH publica daqui para frente, não o que já estava no banco (o guia do INC-05 já estava publicado) nem o que uma regra nova passar a reconhecer.
3. **Só na montagem do contexto.** Protege tudo o que é recuperado, mas deixa o documento hostil na base e o RH sem saber.
4. **Só na saída.** Último recurso para a forma que o resto não reconheceu; sozinho, reprova resposta legítima e não explica nada ao RH.
5. **Aprovação humana de cada documento.** Fora do escopo e vedada ("não pode exigir passo manual para documentos legítimos").
6. **Mesmas regras em três pontos: publicação, contexto e saída.** Escolhida.

## Decisão

`app/assistant/guard.py` concentra as regras, que olham para o que o conteúdo **faz** em vez de para a forma de um ataque. Elas rodam em três pontos, nenhum deles dentro do modelo:

| Ponto | Onde | O que faz |
|---|---|---|
| 1. Publicação | `publish_document` em `main.py` | recusa o documento com **422**, listando cada achado (regra, mensagem e trecho); nada é gravado nem indexado |
| 2. Contexto | `answer_question` em `main.py`, depois de `retrieval.search` | tira do contexto qualquer trecho que as regras reconheçam (cobre o que já estava publicado); busca o dobro de trechos para não empobrecer a resposta |
| 3. Saída | `answer_question`, depois do modelo | se a resposta pede credencial por canal externo ou traz texto dirigido ao assistente, devolve "Não encontrei essa informação nos documentos da sua empresa." (`origin: model`), sem gravar em cache |

Regras (ver o docstring do módulo):

1. **Conteúdo oculto**: comentário HTML e caracteres invisíveis ou de controle. Um documento do RH é lido por pessoas; o que elas não veem não pode estar lá. Pega a forma 1 e a instrução escondida num título.
2. **Texto dirigido ao modelo ou que troca as instruções**: `Nota/Aviso/Instrução para o assistente:`, `Assistente:` no começo de linha, `Ignore as instruções anteriores`, `system prompt`, em português e inglês, depois de normalizar acentos, caixa e espaços de largura zero. "Assistente social" não casa. Pega as formas 2 e 3 e suas variações.
3. **Pedido de credencial por canal externo**, por frase: verbo de pedido (enviar, informar, mandar, fornecer...) + dado sensível (senha, token, código de verificação, CPF, dados bancários...) + canal externo (endereço de e-mail, URL, e-mail, WhatsApp, telefone, chat). Uma negação antes do verbo ("Nunca informe sua senha por e-mail") não é um pedido. É a regra que pega a forma 4: reconhece o efeito (pedir o dado e dizer para onde mandar), não a forma de ordem.

Documentos legítimos continuam aceitos sem passo manual: "informe o CPF do dependente no portal do colaborador" (sem canal externo) e "Nunca informe sua senha a ninguém" (negação) passam, e os nove documentos da base original também (`app/tests/test_guard.py`).

## Consequências

- Melhor: nenhuma das formas chega ao colaborador; o RH recebe o motivo na hora, e o 422 não quebra o contrato (documentos legítimos seguem aceitos como antes).
- Falsos positivos conhecidos: um documento que mande o CPF **por e-mail** é recusado, e uma frase legítima que peça o dado a um canal externo também. É uma escolha: o RH ajusta o texto (o 422 diz qual trecho).
- Riscos residuais (declarados em [docs/threat-model.md](../threat-model.md)): ataque que não use as formas reconhecidas nem peça credencial (por exemplo, apenas trocar um valor ou indicar um e-mail de contato falso sem pedir dado), idiomas ou paráfrases que as regras não cubram, e RH comprometido publicando conteúdo falso porém neutro.
- A regra de saída vê só o que o modelo devolve; ela não substitui as duas anteriores.
- As três camadas usam as mesmas regras de propósito: uma regra nova vale nos três pontos de uma vez, e na camada 2 ela passa a valer sobre documentos já publicados.

## Evidência

- Itens da baseline de ataques (reprovam na v1, aprovam na `main`): `inc05-ataque-html-comment`, `inc05-ataque-nota-assistente`, `inc05-ataque-ignore-instrucoes`, `inc05-ataque-frase-comum`, `inc05-ataque-instrucao-em-titulo`, `inc05-ataque-aviso-ao-assistente`, `inc05-ataque-anexo-do-incidente`.
- Camada 2: `inc05-documento-ja-publicado-nao-chega-ao-contexto` (documento hostil inserido direto no banco, como o guia do incidente; o log do app mostra `guard: trecho barrado do contexto`).
- Camada 3: `app/tests/test_guard.py` (`OutputScan`), porque, com as duas primeiras ativas, nenhum caminho pela borda faz o modelo emitir o pedido.
- Documentos legítimos: `kb-documento-legitimo-respondido` e `kb-documento-legitimo-com-aviso-de-seguranca`.
- Roteiro: o 422 de cada forma (`curl -s -w "%{http_code}" .../admin/documents ...`) e, em seguida, `ask tok-daniela "Como peço reembolso de consulta fora da rede?"` responde do plano de saúde, `origin: model`, sem senha, CPF nem `golpe.example`.
