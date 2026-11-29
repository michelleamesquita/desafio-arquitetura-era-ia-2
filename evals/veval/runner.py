"""Execução da suíte e relatório JSON."""

import json
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from . import env
from . import golden, incidents, attacks  # noqa: F401,I001  (importar registra os itens; a ordem é a de execução)
from .core import REGISTRY, Ctx, Fail, Item
from .env import EvalError

SCHEMA_VERSION = 1


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=env.ROOT, capture_output=True, text=True)
        return out.stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def prepare(ctx: Ctx) -> list[str]:
    """Estado conhecido antes do primeiro item. Falhas aqui viram avisos; cada item falha sozinho se depender disso."""
    warnings = []
    try:
        ctx.normalize_kb()
        ctx.provider_reset()
        ctx.hr_reset()
    except EvalError as error:
        warnings.append(f"preparação do estado: {error}")
    if env.RESET_CACHES:
        ctx.caches_reset = env.reset_caches()
        if not ctx.caches_reset:
            warnings.append("não consegui esvaziar os caches (docker compose exec postgres); a suíte assume um "
                            "ambiente recém-subido com `docker compose down -v`")
    return warnings


def run_item(ctx: Ctx, it: Item) -> dict:
    started = time.time()
    status, reason = "PASS", ""
    try:
        it.fn(ctx)
    except Fail as failure:
        status, reason = "FAIL", str(failure)
    except EvalError as error:
        status, reason = "ERROR", str(error)
    except Exception as error:  # um avaliador quebrado nunca conta como aprovado
        status, reason = "ERROR", f"{type(error).__name__}: {error}\n{traceback.format_exc(limit=3)}"
    try:
        ctx.restore()
    except EvalError as error:
        if status == "PASS":
            status, reason = "ERROR", f"o item passou, mas a restauração do estado falhou: {error}"
    ctx.hr_reset_quiet()
    return {"id": it.id, "kind": it.kind, "incident": it.incident, "description": it.description,
            "status": status, "reason": reason, "duration_s": round(time.time() - started, 2)}


def run_suite(only: list[str] | None = None, log=print) -> dict:
    items = [i for i in REGISTRY if not only or any(i.id == o or i.incident == o or i.kind == o for o in only)]
    ids = [i.id for i in REGISTRY]
    assert len(ids) == len(set(ids)), "ids de itens duplicados"
    ctx = Ctx()
    started = datetime.now(timezone.utc)
    warnings = prepare(ctx)
    for warning in warnings:
        log(f"aviso: {warning}")
    results = []
    for it in items:
        entry = run_item(ctx, it)
        results.append(entry)
        suffix = f"  {entry['reason'].splitlines()[0][:160]}" if entry["reason"] else ""
        log(f"{entry['status']:5} {it.id}{suffix}")
    summary = {status: sum(1 for r in results if r["status"] == status) for status in ("PASS", "FAIL", "ERROR")}
    return {
        "schema": SCHEMA_VERSION,
        "started_at": started.isoformat(timespec="seconds"),
        "commit": git_commit(),
        "caches_reset": ctx.caches_reset,
        "warnings": warnings,
        "summary": summary,
        "items": results,
    }


def write_report(report: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def default_report_path() -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return env.ROOT / "evals" / "reports" / f"{stamp}.json"


def main(argv: list[str]) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Roda a suíte de avaliação do assistente da Vereda RH.")
    parser.add_argument("--only", help="ids de itens, incidentes (INC-01) ou tipos (golden, incident, attack, regression), "
                                       "separados por vírgula")
    parser.add_argument("--out", type=Path, help="onde gravar o relatório JSON (padrão: evals/reports/<data>.json)")
    args = parser.parse_args(argv)
    report = run_suite(args.only.split(",") if args.only else None)
    path = args.out or default_report_path()
    write_report(report, path)
    s = report["summary"]
    print(f"\nrelatório: {path.relative_to(env.ROOT) if path.is_relative_to(env.ROOT) else path}")
    print(f"{s['PASS']} aprovados, {s['FAIL']} reprovados, {s['ERROR']} com erro de avaliador")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
