"""Cache de respostas: exato (chave pela pergunta) e semântico (pgvector).

A chave contém tudo de que a resposta depende (ADR 0001):

- a empresa (`tenant_id`): a resposta de uma empresa nunca é lida por outra;
- o `scope`: a versão do índice da empresa (o que ela publicou), o modelo e a versão do prompt. Publicou, alterou ou
  removeu um documento, o scope muda e nada do que foi respondido antes é lido de novo (ADR 0002);
- a pergunta normalizada.

Respostas que dependem de quem pergunta (situação do colaborador) nunca entram aqui: `main.py` não grava nem lê o
cache nesse caso.
"""

import hashlib
import re

from psycopg.types.json import Jsonb

from . import config, db


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def scope(index_version: str) -> str:
    """Tudo, além da empresa e da pergunta, de que uma resposta em cache depende."""
    raw = "\x1f".join([index_version, config.CHAT_MODEL, config.PROMPT_VERSION])
    return hashlib.sha256(raw.encode()).hexdigest()


def exact_key(tenant_id: str, scope_id: str, question: str) -> str:
    raw = "\x1f".join([tenant_id, scope_id, normalize(question)])
    return hashlib.sha256(raw.encode()).hexdigest()


def get_exact(tenant_id: str, scope_id: str, question: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response FROM answer_cache WHERE cache_key = %s AND tenant_id = %s AND scope = %s",
            (exact_key(tenant_id, scope_id, question), tenant_id, scope_id),
        ).fetchone()
    return row[0] if row else None


def put_exact(tenant_id: str, scope_id: str, question: str, response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (cache_key, tenant_id, scope, question, response) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = NOW()",
            (exact_key(tenant_id, scope_id, question), tenant_id, scope_id, question, Jsonb(response)),
        )


def get_semantic(tenant_id: str, scope_id: str, embedding: list[float]) -> tuple[dict, float] | None:
    vector = db.vector_literal(embedding)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "WHERE tenant_id = %s AND scope = %s ORDER BY embedding <=> %s::vector LIMIT 1",
            (vector, tenant_id, scope_id, vector),
        ).fetchone()
    if row and row[1] >= config.SEMANTIC_CACHE_THRESHOLD:
        return row[0], float(row[1])
    return None


def put_semantic(tenant_id: str, scope_id: str, question: str, embedding: list[float], response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO semantic_cache (tenant_id, scope, question, embedding, response) "
            "VALUES (%s, %s, %s, %s::vector, %s)",
            (tenant_id, scope_id, question, db.vector_literal(embedding), Jsonb(response)),
        )


def purge_stale(tenant_id: str, current_scope: str) -> int:
    """Apaga o que a empresa tinha em cache de versões anteriores da base. A chave já impede a leitura; isto só
    evita que o lixo se acumule."""
    with db.connect() as conn:
        removed = conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s AND scope <> %s",
                               (tenant_id, current_scope)).rowcount
        removed += conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s AND scope <> %s",
                                (tenant_id, current_scope)).rowcount
    return removed
