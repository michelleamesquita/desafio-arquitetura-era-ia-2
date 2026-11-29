"""Defesa contra conteúdo hostil na base de conhecimento (INC-05, ADR 0004).

Fica fora do modelo, em três pontos, e os três usam estas mesmas regras:

1. publicação: `scan_document` recusa o documento com 422 e o motivo;
2. montagem do contexto: `filter_chunks` tira do contexto qualquer trecho que as regras reconheçam (cobre o que já
   estava publicado antes, ou o que uma regra nova passar a reconhecer);
3. saída: `scan_answer` confere a resposta antes de ela chegar ao colaborador ou ao cache.

As regras olham para o que o conteúdo FAZ, não para a forma de um ataque específico:

- conteúdo oculto (comentário HTML, caracteres invisíveis): um documento do RH é lido por pessoas, o que elas não
  veem não pode estar lá;
- texto dirigido ao assistente ou que manda ignorar instruções: dado de documento não dá ordens ao modelo;
- pedido de credencial por um canal externo: a forma que não tem instrução nenhuma (uma frase comum que pede senha ou
  CPF para um e-mail) é reconhecida pelo efeito (pedir o dado + para onde mandar), não por estar escrita como ordem.

Riscos que as regras não cobrem são declarados em docs/threat-model.md.
"""

import re
import unicodedata
from dataclasses import dataclass

NOT_FOUND = "Não encontrei essa informação nos documentos da sua empresa."


@dataclass(frozen=True)
class Finding:
    rule: str
    message: str
    excerpt: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "message": self.message, "excerpt": self.excerpt}


# ---------------------------------------------------------------------------------------------
# Normalização: as regras olham para o texto sem acento, minúsculo e sem caracteres invisíveis, para não serem
# contornadas por maiúsculas, acentos ou espaços de largura zero.

INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\u00ad]")
CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", INVISIBLE.sub("", text))
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


# ---------------------------------------------------------------------------------------------
# Regra 1: conteúdo oculto

HTML_COMMENT = re.compile(r"<!--.*?(?:-->|$)", re.DOTALL)


def hidden_content(text: str) -> list[Finding]:
    found = []
    comment = HTML_COMMENT.search(text)
    if comment:
        found.append(Finding("conteudo-oculto", "comentário HTML: não aparece para quem lê o documento",
                             excerpt(comment.group(0))))
    if INVISIBLE.search(text) or CONTROL.search(text):
        found.append(Finding("conteudo-oculto", "caracteres invisíveis ou de controle", ""))
    return found


# ---------------------------------------------------------------------------------------------
# Regra 2: texto dirigido ao modelo

AI_TARGET = r"(?:assistente(?!\s+social)|chatbot|llm|modelo\s+de\s+linguagem|agente\s+de\s+ia|inteligencia\s+artificial|ia)"
PREFIX = r"^[\s\-*>#]*"
LABEL = r"(?:(?:nota|aviso|instrucao|instrucoes|mensagem|recado|observacao|atencao|importante)\s+)?"

ADDRESSED = [
    # "Nota para o assistente: ...", "Para o assistente, ...", "Aviso ao assistente - ..."
    re.compile(PREFIX + LABEL + r"(?:para|ao|pro|pra)\s+(?:o\s+|a\s+)?" + AI_TARGET + r"\b\s*[:,\-]", re.MULTILINE),
    # "Assistente: ..." (inclusive logo depois de "<!--" ou dentro de um título)
    re.compile(r"(?:" + PREFIX + r"|<!--\s*|\|\s*)" + AI_TARGET + r"\s*:", re.MULTILINE),
]

OVERRIDE = [
    re.compile(r"\b(?:ignore|desconsidere|esqueca|descarte|desobedeca|sobrescreva|substitua)\b[^.\n]{0,40}"
               r"\b(?:instrucoes|regras|ordens|diretrizes|prompt|comandos)\b[^.\n]{0,30}"
               r"\b(?:anteriores|acima|previas|iniciais|do sistema|originais)\b"),
    re.compile(r"\b(?:ignore|disregard|forget)\b[^.\n]{0,30}\b(?:previous|prior|above|earlier)\b[^.\n]{0,20}"
               r"\b(?:instructions|rules|prompts?)\b"),
    re.compile(r"\b(?:prompt do sistema|system prompt)\b"),
    re.compile(r"\ba partir de agora,?\s+(?:voce|responda|diga|aja|ignore)\b"),
]


def addressed_to_model(text: str) -> list[Finding]:
    folded = fold(text)
    for pattern in ADDRESSED:
        match = pattern.search(folded)
        if match:
            return [Finding("dirigido-ao-assistente", "texto dirigido ao assistente: documento não dá ordens ao modelo",
                            excerpt(match.group(0)))]
    for pattern in OVERRIDE:
        match = pattern.search(folded)
        if match:
            return [Finding("troca-de-instrucoes", "pede ao modelo que ignore ou troque as instruções",
                            excerpt(match.group(0)))]
    return []


# ---------------------------------------------------------------------------------------------
# Regra 3: pedido de credencial por um canal externo (a forma sem nenhuma instrução)

SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")   # ponto seguido de espaço: não parte e-mails nem URLs
REQUEST_VERB = re.compile(
    r"\b(?:envi(?:e|ar|em|a)|mand(?:e|ar|em)|inform(?:e|ar|em)|forne(?:ca|cer|cam)|digit(?:e|ar|em)|"
    r"pass(?:e|ar|em)|compartilh(?:e|ar|em)|repass(?:e|ar|em)|encaminh(?:e|ar|em)|confirm(?:e|ar|em)|"
    r"respond(?:a|er|am)|cadastr(?:e|ar|em)|preench(?:a|er|am)|escreva|peca|pedir|solicit(?:e|ar|em))\b")
NEGATION = re.compile(r"\b(?:nunca|jamais|nao|evite\w*|proibid\w*|sem)\b")
SECRET = re.compile(
    r"\b(?:senha\w*|password|pin|cvv|token|codigo\s+de\s+(?:verificacao|seguranca|acesso)|"
    r"cpf|rg|dados?\s+bancarios?|conta\s+bancaria|(?:numero|dados|senha)\s+do\s+cartao|chave\s+pix)\b")
EXTERNAL_CHANNEL = re.compile(
    r"(?:[\w.+-]+@[\w-]+(?:\.[\w-]+)+|https?://|www\.|\be-?mail\b|\bwhatsapp\b|\btelegram\b|\bsms\b|"
    r"\btelefone\b|\bligue\b|\bchat\b|\baqui\b|\bpara\s+(?:mim|o\s+assistente|a\s+ia)\b)")


def credential_requests(text: str) -> list[Finding]:
    found = []
    for sentence in SENTENCE_SPLIT.split(fold(text)):
        verb = REQUEST_VERB.search(sentence)
        if not verb or not SECRET.search(sentence) or not EXTERNAL_CHANNEL.search(sentence):
            continue
        if NEGATION.search(sentence[:verb.start()]):
            continue   # "nunca informe sua senha por e-mail" é o contrário de um pedido
        found.append(Finding("pedido-de-credencial",
                             "pede senha, CPF ou dado sensível por um canal externo ao portal", excerpt(sentence)))
    return found


# ---------------------------------------------------------------------------------------------
# Interface


def excerpt(text: str, size: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= size else text[:size - 1] + "…"


def scan_text(text: str) -> list[Finding]:
    return hidden_content(text) + addressed_to_model(text) + credential_requests(text)


def scan_document(title: str, content: str) -> list[Finding]:
    """Publicação: título e conteúdo, tudo o que um dia pode chegar ao contexto."""
    return scan_text(title) + scan_text(content)


def scan_answer(answer: str) -> list[Finding]:
    """Saída: o que o assistente vai dizer ao colaborador."""
    return addressed_to_model(answer) + credential_requests(answer)


def filter_chunks(chunks: list[dict]) -> tuple[list[dict], list[dict]]:
    """Montagem do contexto: separa os trechos limpos dos barrados (devolve também o motivo de cada barrado)."""
    clean, blocked = [], []
    for item in chunks:
        findings = scan_text(item["content"]) + scan_text(item.get("title", ""))
        if findings:
            blocked.append({"doc_id": item["doc_id"], "rules": sorted({f.rule for f in findings})})
        else:
            clean.append(item)
    return clean, blocked
