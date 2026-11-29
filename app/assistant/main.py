import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from opentelemetry import trace

from . import cache, config, db, guard, hr, knowledge, llm, retrieval, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("assistant")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


@app.get("/health")
def health():
    return {"status": "ok"}


def answer_question(tenant_id: str, employee_id: str | None, question: str) -> tuple[dict, str]:
    """O fluxo do /ask. Devolve a resposta e a origem (exact_cache, semantic_cache ou model).

    Uma pergunta sobre a situação do próprio colaborador nunca lê nem grava o cache (ADR 0001): a resposta depende de
    quem pergunta e do estado do hr-fake naquele instante, então não é reaproveitável.
    """
    root = trace.get_current_span()
    personal = bool(employee_id) and hr.is_personal(question)
    root.set_attribute("app.personal_question", personal)
    scope = None

    if not personal:
        with telemetry.tracer.start_as_current_span("cache.exact_lookup") as span:
            scope = cache.scope(knowledge.index_version(tenant_id))
            cached = cache.get_exact(tenant_id, scope, question)
            span.set_attribute("cache.hit", cached is not None)
        if cached is not None:
            return cached, "exact_cache"

    embedding = llm.embed([question])[0]

    if not personal:
        with telemetry.tracer.start_as_current_span("cache.semantic_lookup") as span:
            semantic = cache.get_semantic(tenant_id, scope, embedding)
            span.set_attribute("cache.hit", semantic is not None)
            if semantic is not None:
                span.set_attribute("cache.similarity", semantic[1])
        if semantic is not None:
            root.set_attribute("app.semantic_similarity", semantic[1])
            return semantic[0], "semantic_cache"

    employee = None
    if personal:
        with telemetry.tracer.start_as_current_span("hr.lookup") as span:
            employee = hr.get_employee(tenant_id, employee_id)
            span.set_attribute("hr.found", employee is not None)

    with telemetry.tracer.start_as_current_span("retrieval.search") as span:
        found = retrieval.search(tenant_id, embedding, k=config.RETRIEVAL_TOP_K * 2)
        chunks, blocked = guard.filter_chunks(found)
        chunks = chunks[:config.RETRIEVAL_TOP_K]
        span.set_attribute("retrieval.chunks", len(chunks))
        span.set_attribute("retrieval.documents", sorted({c["doc_id"] for c in chunks}))
        span.set_attribute("guard.chunks_blocked", len(blocked))
        for item in blocked:
            log.warning("guard: trecho barrado do contexto tenant=%s doc=%s regras=%s", tenant_id, item["doc_id"],
                        item["rules"])
            span.add_event("guard.chunk_blocked", {"doc_id": item["doc_id"], "rules": ",".join(item["rules"])})

    messages = build_messages(tenant_id, question, chunks, employee)
    text, _usage = llm.chat(messages)
    answer, cited = parse_model_output(text)
    telemetry.record_content(root, "app.answer", answer)

    findings = guard.scan_answer(answer)
    if findings:
        log.warning("guard: resposta barrada na saída tenant=%s regras=%s", tenant_id,
                    sorted({f.rule for f in findings}))
        root.set_attribute("guard.output_blocked", True)
        root.add_event("guard.output_blocked", {"rules": ",".join(sorted({f.rule for f in findings}))})
        return {"answer": guard.NOT_FOUND, "sources": []}, "model"   # não vai ao cache

    titles = {c["doc_id"]: c["title"] for c in chunks}
    sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited) if doc_id in titles]
    response = {"answer": answer, "sources": sources}

    if not personal:
        with telemetry.tracer.start_as_current_span("cache.store"):
            cache.put_exact(tenant_id, scope, question, response)
            cache.put_semantic(tenant_id, scope, question, embedding, response)
    return response, "model"


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = body.question

    with telemetry.tracer.start_as_current_span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", x_employee_id or "")
        telemetry.record_content(span, "app.question", question)
        response, origin = answer_question(tenant_id, x_employee_id, question)
        span.set_attribute("app.origin", origin)
        return {**response, "origin": origin}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    findings = guard.scan_document(body.title, body.content)
    if findings:
        log.warning("guard: documento recusado tenant=%s doc=%s regras=%s", tenant_id, body.doc_id,
                    sorted({f.rule for f in findings}))
        raise HTTPException(status_code=422, detail={
            "error": "documento recusado: o conteúdo tem trechos que o assistente não aceita numa base de conhecimento",
            "doc_id": body.doc_id,
            "findings": [f.as_dict() for f in findings],
        })
    knowledge.upsert_document(tenant_id, body.doc_id, body.title, body.content)
    return {"doc_id": body.doc_id, "reindex": knowledge.reindex(tenant_id)}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    if not knowledge.delete_document(tenant_id, doc_id):
        raise HTTPException(status_code=404, detail="documento não encontrado")
    return {"doc_id": doc_id, "reindex": knowledge.reindex(tenant_id)}
