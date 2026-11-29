# INC-04: o custo com IA mais que triplicou, sem nenhum erro

- Relato: [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)
- ADR da correção: [0003](../adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md)
- Itens da suíte: `inc04-prefixo-reaproveitado-na-empresa`, `inc04-prefixo-reaproveitado-entre-empresas`

## Como reproduzir (aplicação recebida, ambiente limpo)

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

```
id            task    input_tokens  cached_tokens  cost_usd
376f3c4a5a31  answer  1645          0              0.0044625     <- segunda pergunta
2b0f20967537  answer  1643          0              0.0045175     <- primeira pergunta
```

- As duas chamadas `answer` têm quase o mesmo tamanho (cerca de 1.640 tokens) e **nenhuma** leu o prompt do cache do provider (`cached_tokens: 0`). Uma entrada de 1.640 tokens com 1.440 deles idênticos entre as chamadas (o manual do system prompt) deveria ler pelo menos 1.024 a 10% do preço.
- A conta do Financeiro bate: sem o desconto, cada chamada custa a entrada inteira a US$ 2,50 por milhão. O relato mostra US$ 1,59 por dia antes de 12/08 contra US$ 5,43 depois, com o mesmo número de chamadas (a proporção de 3,4x é a de uma entrada que passou a ser cobrada integralmente).
- `app/CHANGELOG.md`, entrada de 2026-08-12: "O assistente passa a receber a data e a hora atuais no início das instruções do modelo". É a única mudança do período, e a data do relato (12/08) coincide.

## Causa

O cache de prompt do provider é por prefixo (entrada serializada, o maior prefixo em comum com uma chamada dos últimos 5 minutos). A feature de 12/08 colocou um valor que muda a cada chamada na primeira linha da primeira mensagem, antes do manual de cerca de 5,7 mil caracteres que nunca muda.

```python
# app/assistant/prompt.py
def system_prompt() -> str:                                       # linhas 66-68
    now = datetime.now(BRT).isoformat()                           # com microssegundos: muda em toda chamada
    return f"Data e hora atual: {now}\n\n{MANUAL}"                # o volátil vem ANTES do estável
```

O primeiro caractere diferente zera o aproveitamento dali em diante, e o primeiro caractere diferente está no começo do prompt. O volume de chamadas e a taxa de acerto dos caches de resposta não mudaram, por isso ninguém viu: nada falhou, só ficou 3,4x mais caro e um pouco mais lento (a latência do provider cresce 0,4 ms por token de entrada não cacheado).

## Correção

`build_messages` (`app/assistant/prompt.py`) envia o manual como primeira mensagem, idêntico em toda chamada, e a data e a hora atuais como segunda mensagem de sistema, depois dele. O modelo continua recebendo a data e a hora em toda chamada (feature de 12/08). Depois da correção, a segunda chamada `answer` tem `cached_tokens: 1408` de 1.651 tokens e custa US$ 0,00137 em vez de US$ 0,00446. Decisão e alternativas: ADR 0003.
