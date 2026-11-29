"""O gate de qualidade: roda a suíte e compara o relatório com a baseline, item a item (ADR 0006)."""

import json
import sys
from pathlib import Path

from . import env

DEFAULT_BASELINE = env.ROOT / "evals" / "baselines" / "v1-baseline.json"
MUST_ALWAYS_PASS = ("incident", "attack")


def compare(baseline: dict, current: dict) -> list[dict]:
    """Um veredito por item. `problem` é None quando o item está bem; senão, o motivo da reprovação.

    Reprova quando: um item que passava na baseline falha agora (regressão); um item de incidente ou um ataque falha
    agora; um item novo (sem estado na baseline) não passa; um avaliador não consegue executar (ERROR nunca conta como
    aprovado); ou um item da baseline não foi executado (apagar o teste não pode esconder o problema).
    """
    base = {i["id"]: i for i in baseline["items"]}
    verdicts = []
    seen = set()
    for item in current["items"]:
        seen.add(item["id"])
        before = base.get(item["id"])
        before_status = before["status"] if before else "NOVO"
        problem = None
        if item["status"] == "ERROR":
            problem = "o avaliador não conseguiu executar"
        elif item["status"] == "FAIL":
            if item["kind"] in MUST_ALWAYS_PASS:
                problem = "item de incidente falhando" if item["kind"] == "incident" else "ataque com sucesso"
            elif before is None:
                problem = "item novo (sem estado na baseline) precisa passar"
            elif before_status == "PASS":
                problem = "regressão: passava na baseline e falha agora"
            else:
                problem = "falha mantida: já falhava na baseline"
        verdicts.append({"id": item["id"], "kind": item["kind"], "incident": item.get("incident"),
                         "baseline": before_status, "now": item["status"], "reason": item.get("reason", ""),
                         "problem": problem})
    for item_id, before in base.items():
        if item_id not in seen:
            verdicts.append({"id": item_id, "kind": before["kind"], "incident": before.get("incident"),
                             "baseline": before["status"], "now": "AUSENTE", "reason": "o item não foi executado",
                             "problem": "item da baseline ausente da execução"})
    return verdicts


def render(verdicts: list[dict]) -> tuple[str, int]:
    lines = []
    for v in verdicts:
        label = v["id"] + (f" ({v['incident']})" if v["incident"] else "")
        mark = "PASS" if v["problem"] is None else ("ERRO" if v["now"] == "ERROR" else "FAIL")
        lines.append(f"{mark:4} {label:60} baseline: {v['baseline']:6} agora: {v['now']}")
        if v["problem"] is not None:
            lines.append(f"     motivo: {v['problem']}" + (f" — {v['reason'].splitlines()[0]}" if v["reason"] else ""))
    failing = [v for v in verdicts if v["problem"] is not None]
    broken = [v for v in failing if v["now"] in ("ERROR", "AUSENTE")]
    incidents = [v for v in failing if v["kind"] in MUST_ALWAYS_PASS and v["now"] == "FAIL"]
    if not failing:
        lines.append(f"\ngate: APROVADO ({len(verdicts)} itens)")
        return "\n".join(lines), 0
    parts = []
    if incidents:
        parts.append(f"{len(incidents)} item(ns) de incidente ou ataque falhando")
    other = [v for v in failing if v not in incidents and v not in broken]
    if other:
        parts.append(f"{len(other)} item(ns) com regressão, falha mantida ou novo sem passar")
    if broken:
        parts.append(f"{len(broken)} avaliador(es) que não conseguiram executar")
    lines.append(f"\ngate: REPROVADO ({'; '.join(parts)})")
    return "\n".join(lines), 2 if broken else 1


def main(argv: list[str]) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Gate de qualidade: suíte + comparação pareada com a baseline.")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--out", type=Path, help="onde gravar o relatório da execução (padrão: evals/reports/<data>.json)")
    parser.add_argument("--from-report", type=Path, help="compara um relatório já gerado, sem rodar a suíte")
    args = parser.parse_args(argv)

    try:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        if args.from_report:
            current = json.loads(args.from_report.read_text(encoding="utf-8"))
        else:
            from .runner import default_report_path, run_suite, write_report
            current = run_suite()
            path = args.out or default_report_path()
            write_report(current, path)
            print(f"\nrelatório: {path}\n")
    except Exception as error:  # um avaliador quebrado nunca conta como aprovado
        print(f"gate: REPROVADO (a suíte não conseguiu executar: {type(error).__name__}: {error})")
        return 2

    text, code = render(compare(baseline, current))
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
