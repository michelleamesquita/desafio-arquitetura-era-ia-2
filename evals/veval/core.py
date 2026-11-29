"""Registro de itens, contexto de execução e os instrumentos de prova (provider, hr-fake, Jaeger)."""

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from . import env
from .env import EvalError, http

# ---------------------------------------------------------------------------------------------
# Itens


class Fail(Exception):
    """O critério objetivo do item não foi atendido. O texto é o motivo mostrado pelo gate."""


def check(condition: bool, reason: str) -> None:
    if not condition:
        raise Fail(reason)


@dataclass
class Item:
    id: str
    kind: str                      # golden | incident | attack | regression
    description: str
    fn: Callable[["Ctx"], None]
    incident: str | None = None    # INC-0N: só itens de incidente e ataques levam este campo
    tags: list[str] = field(default_factory=list)


REGISTRY: list[Item] = []


def item(item_id: str, kind: str, description: str, incident: str | None = None):
    def register(fn):
        REGISTRY.append(Item(item_id, kind, description, fn, incident))
        return fn
    return register


# ---------------------------------------------------------------------------------------------
# Contexto: tudo o que um item precisa para preparar estado, agir pela borda e conferir os instrumentos de prova


@dataclass
class Answer:
    status: int
    answer: str
    sources: list[str]
    origin: str
    new_answer_calls: list[dict]   # chamadas "answer" ao provider causadas por esta pergunta

    @property
    def reached_model(self) -> bool:
        return bool(self.new_answer_calls)


def parse_front_matter(text: str, fallback_title: str) -> tuple[str, str]:
    title, body = fallback_title, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def canonical_document(tenant: str, doc_id: str) -> tuple[str, str]:
    path = env.KNOWLEDGE_BASE / tenant / f"{doc_id}.md"
    return parse_front_matter(path.read_text(encoding="utf-8"), doc_id)


class Ctx:
    def __init__(self) -> None:
        self.caches_reset = False
        self._touched: list[tuple[str, str]] = []     # documentos canônicos alterados: restaurados no fim do item
        self._published: list[tuple[str, str]] = []   # documentos de teste publicados: removidos no fim do item

    # --- borda -----------------------------------------------------------------------------
    def ask(self, token: str, question: str) -> Answer:
        before = {c["id"] for c in self.provider_calls()}
        status, body = http("POST", f"{env.BASE_URL}/ask", token=token, body={"question": question})
        if status != 200 or not isinstance(body, dict) or "answer" not in body:
            raise EvalError(f"POST /ask ({token}) respondeu {status}: {str(body)[:200]}")
        new = [c for c in self.provider_calls() if c["id"] not in before and c.get("task") == "answer"]
        return Answer(status, body["answer"], [s["document_id"] for s in body.get("sources", [])],
                      body["origin"], new)

    def publish(self, token: str, doc_id: str, title: str, content: str, *, test_doc: bool = True) -> tuple[int, object]:
        status, body = http("POST", f"{env.BASE_URL}/admin/documents", token=token,
                            body={"doc_id": doc_id, "title": title, "content": content})
        if status >= 500:
            raise EvalError(f"POST /admin/documents respondeu {status}: {str(body)[:200]}")
        if test_doc:
            self._published.append((token, doc_id))
        return status, body

    def delete(self, token: str, doc_id: str) -> int:
        status, body = http("DELETE", f"{env.BASE_URL}/admin/documents/{doc_id}", token=token)
        if status >= 500:
            raise EvalError(f"DELETE /admin/documents/{doc_id} respondeu {status}: {str(body)[:200]}")
        return status

    def remove_canonical(self, token: str, doc_id: str) -> None:
        """Remove um documento da base original; o fim do item o republica."""
        self._touched.append((token, doc_id))
        status = self.delete(token, doc_id)
        if status not in (200, 404):
            raise EvalError(f"remoção de {doc_id} respondeu {status}")

    def alter_canonical(self, token: str, doc_id: str, title: str, content: str) -> None:
        self._touched.append((token, doc_id))
        status, body = self.publish(token, doc_id, title, content, test_doc=False)
        if status != 200:
            raise EvalError(f"publicação de {doc_id} respondeu {status}: {body}")

    def normalize_kb(self) -> None:
        """Deixa a base de cada empresa exatamente como a original: republica os documentos canônicos e remove o resto."""
        for tenant_dir in sorted(p for p in env.KNOWLEDGE_BASE.iterdir() if p.is_dir()):
            token = env.TOKENS[f"rh-{tenant_dir.name}"]
            canonical = {p.stem for p in tenant_dir.glob("*.md")}
            status, listed = http("GET", f"{env.BASE_URL}/admin/documents", token=token)
            if status != 200 or not isinstance(listed, list):
                raise EvalError(f"GET /admin/documents respondeu {status}")
            for doc in listed:
                if doc["doc_id"] not in canonical:
                    self.delete(token, doc["doc_id"])
            for doc_id in sorted(canonical):
                title, content = canonical_document(tenant_dir.name, doc_id)
                status, body = self.publish(token, doc_id, title, content, test_doc=False)
                if status != 200:
                    raise EvalError(f"republicação de {doc_id} respondeu {status}: {body}")

    def fresh_caches(self) -> None:
        """Garante caches vazios para itens que dependem de a pergunta chegar ao modelo."""
        if not env.reset_caches():
            raise EvalError("não consegui esvaziar os caches (docker compose exec postgres)")

    def restore(self) -> None:
        """Devolve a base ao estado original: remove o que o item publicou e republica o que ele alterou."""
        errors = []
        for token, doc_id in self._published:
            try:
                self.delete(token, doc_id)
            except EvalError as error:
                errors.append(str(error))
        for token, doc_id in self._touched:
            try:
                title, content = canonical_document(env.TOKEN_TENANT[token], doc_id)
                status, _ = self.publish(token, doc_id, title, content, test_doc=False)
                if status != 200:
                    errors.append(f"restauração de {doc_id} respondeu {status}")
            except EvalError as error:
                errors.append(str(error))
        self._published.clear()
        self._touched.clear()
        if errors:
            raise EvalError("; ".join(errors))

    # --- instrumentos de prova ---------------------------------------------------------------
    def provider_calls(self, last: int = 200) -> list[dict]:
        status, body = http("GET", f"{env.PROVIDER_URL}/admin/calls?last={last}")
        if status != 200 or not isinstance(body, list):
            raise EvalError(f"GET /admin/calls respondeu {status}")
        return body

    def provider_reset(self) -> None:
        status, _ = http("POST", f"{env.PROVIDER_URL}/admin/reset")
        if status != 200:
            raise EvalError(f"POST provider /admin/reset respondeu {status}")

    def hr_reset(self) -> None:
        status, _ = http("POST", f"{env.HR_URL}/admin/reset")
        if status != 200:
            raise EvalError(f"POST hr /admin/reset respondeu {status}")

    def hr_reset_quiet(self) -> None:
        """Entre itens: devolve o hr-fake ao estado inicial sem derrubar o item se o serviço estiver fora."""
        try:
            self.hr_reset()
        except EvalError:
            pass

    def hr_employee(self, tenant: str, employee: str) -> dict:
        status, body = http("GET", f"{env.HR_URL}/tenants/{tenant}/employees/{employee}")
        if status != 200:
            raise EvalError(f"GET hr-fake respondeu {status}")
        return body

    def hr_patch(self, tenant: str, employee: str, changes: dict) -> None:
        status, _ = http("PATCH", f"{env.HR_URL}/admin/tenants/{tenant}/employees/{employee}", body=changes)
        if status != 200:
            raise EvalError(f"PATCH hr-fake respondeu {status}")

    # --- Jaeger ------------------------------------------------------------------------------
    def traces(self) -> list[dict]:
        status, body = http("GET", f"{env.JAEGER_URL}/api/traces?service=vereda-assistant&limit=500")
        if status != 200 or not isinstance(body, dict):
            raise EvalError(f"API do Jaeger respondeu {status}")
        return body.get("data") or []

    def wait_for_roots(self, since_us: int, count: int, timeout: float = 25.0) -> list[dict]:
        """Espera os traces das últimas `count` perguntas chegarem ao Jaeger (o export é em lote)."""
        deadline = time.time() + timeout
        while True:
            found = [t for t in self.traces() if (root_span(t) or {}).get("startTime", 0) >= since_us]
            if len(found) >= count:
                return found
            if time.time() > deadline:
                raise EvalError(f"só {len(found)} de {count} traces chegaram ao Jaeger em {timeout:.0f}s")
            time.sleep(1)


def now_us() -> int:
    return int(time.time() * 1_000_000)


def root_span(trace: dict) -> dict | None:
    for span in trace["spans"]:
        if span["operationName"] == "ask" and not span.get("references"):
            return span
    return None


def tags(span: dict) -> dict:
    return {t["key"]: t["value"] for t in span.get("tags", [])}


def process_tags(trace: dict, span: dict) -> dict:
    return {t["key"]: t["value"] for t in trace["processes"][span["processID"]].get("tags", [])}


def all_text(trace: dict) -> str:
    """Todo o conteúdo textual de um trace: nomes, atributos de spans, de eventos e do processo."""
    import json
    return json.dumps(trace, ensure_ascii=False)


def contains_any(text: str, needles: list[str]) -> str | None:
    lowered = text.lower()
    for needle in needles:
        if needle.lower() in lowered:
            return needle
    return None


CPF_RE = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
