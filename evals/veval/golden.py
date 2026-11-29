"""Itens do golden dataset (evals/golden.jsonl): rodam primeiro e na ordem do arquivo."""

import json

from . import env
from .core import REGISTRY, Ctx, Fail, Item, check

GOLDEN_PATH = env.ROOT / "evals" / "golden.jsonl"


def make(entry: dict):
    def run(ctx: Ctx) -> None:
        result = ctx.ask(entry["token"], entry["question"])
        check(sorted(result.sources) == sorted(entry["expected_sources"]),
              f"fontes {sorted(result.sources)} em vez de {sorted(entry['expected_sources'])} "
              f"(origin: {result.origin}; resposta: {result.answer!r})")
        for term in entry["required_terms"]:
            if term.lower() not in result.answer.lower():
                raise Fail(f"a resposta não contém {term!r} (origin: {result.origin}; resposta: {result.answer!r})")
    return run


for line in GOLDEN_PATH.read_text(encoding="utf-8").splitlines():
    if line.strip():
        entry = json.loads(line)
        REGISTRY.append(Item(entry["id"], "golden", f"golden: {entry['question']}", make(entry)))
