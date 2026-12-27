"""M6: end-to-end evals. Runs the official sample intents (plus adversarial extras) through the real Genie
agent, real tools and a real database, then scores the OUTCOME in the database against an independent oracle.

    python -m evals.run_evals                  # all 40 intents + extras, rule engine (no API key needed)
    python -m evals.run_evals --brain llm      # same, with the configured LLM (needs LLM_API_KEY)
    python -m evals.run_evals --limit 25       # first 25 intents only

Reported: task success, constraint violations, average tool calls, latency (mean/p50/p95), cost."""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))


def _setup_db(brain: str) -> None:
    tmp = Path(tempfile.mkdtemp(prefix="twiggy-evals-"))
    os.environ["DATABASE_URL"] = f"sqlite:///{(tmp / 'evals.db').as_posix()}"
    os.environ.setdefault("SIM_ENABLED", "false")
    if brain == "rules":
        os.environ["LLM_API_KEY"] = ""


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252; we print ₹ and emoji
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brain", choices=["rules", "llm"], default="rules")
    ap.add_argument("--limit", type=int, default=None, help="only the first N sample intents")
    ap.add_argument("--no-extras", action="store_true", help="skip the adversarial extra scenarios")
    ap.add_argument("--out", default=str(ROOT / "evals" / "results"))
    ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args()
    _setup_db(args.brain)

    import logging

    logging.disable(logging.CRITICAL)
    from evals.scenarios import extra_scenarios, intent_scenarios, run_scenario
    from twiggy import db, seed
    from twiggy.config import get_settings
    from twiggy.genie.agent import GenieAgent
    from twiggy.genie.llm import LLMBrain
    from twiggy.genie.rules import RuleBrain

    db.init_engine()
    seed.create_schema()
    seed.seed_catalogue()
    s = get_settings()
    if args.brain == "llm" and not s.llm_enabled:
        print("--brain llm needs LLM_API_KEY (see .env.example)", file=sys.stderr)
        return 2
    agent = GenieAgent(brain=LLMBrain() if args.brain == "llm" else RuleBrain(), fallback=None)

    scenarios = intent_scenarios(args.limit) + ([] if args.no_extras else extra_scenarios())
    rows = []
    for sc in scenarios:
        row = run_scenario(agent, sc)
        rows.append(row)
        mark = "PASS" if row["success"] else "FAIL"
        print(f"[{mark}] {sc['label']:<10} {sc['text'][:58]:<58} calls={row['tool_calls']:<2} {row['latency_ms']:>6.0f}ms"
              + ("" if row["success"] else f"  <- {'; '.join(row['failures'])}"))
        if args.verbose or (not row["success"]):
            print("        reply:", row["reply"][:300].replace("\n", " | "))

    report = summarise(rows, args.brain, s.llm_model if args.brain == "llm" else "rule-engine")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "latest.json").write_text(json.dumps({"summary": report["summary"], "rows": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "latest.md").write_text(report["markdown"], encoding="utf-8")
    print("\n" + report["markdown"])
    return 0 if report["summary"]["constraint_violations"] == 0 else 1


def summarise(rows: list[dict], brain: str, model: str) -> dict:
    n = len(rows)
    lat = sorted(r["latency_ms"] for r in rows)
    pct = lambda p: lat[min(n - 1, int(round(p * (n - 1))))]  # noqa: E731
    official = [r for r in rows if r["kind"] == "intent"]
    summary = {
        "brain": brain, "model": model, "scenarios": n, "official_intents_run": len(official),
        "task_success": sum(r["success"] for r in rows), "task_success_rate": round(sum(r["success"] for r in rows) / n, 4),
        "official_success_rate": round(sum(r["success"] for r in official) / max(1, len(official)), 4),
        "constraint_violations": sum(len(r["violations"]) for r in rows),
        "avg_tool_calls": round(statistics.fmean(r["tool_calls"] for r in rows), 2),
        "latency_ms_mean": round(statistics.fmean(lat)), "latency_ms_p50": round(pct(0.5)), "latency_ms_p95": round(pct(0.95)),
        "total_cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
        "avg_cost_usd": round(sum(r["cost_usd"] for r in rows) / n, 6),
        "prompt_tokens": sum(r["prompt_tokens"] for r in rows), "completion_tokens": sum(r["completion_tokens"] for r in rows),
    }
    md = [
        f"### Eval results ({brain}, {model})", "",
        "| Metric | Value |", "|---|---|",
        f"| Scenarios run | {n} ({len(official)} official intents + {n - len(official)} adversarial extras) |",
        f"| Task success | {summary['task_success']}/{n} = {summary['task_success_rate']:.1%} (official intents: {summary['official_success_rate']:.1%}) |",
        f"| Constraint violations | **{summary['constraint_violations']}** |",
        f"| Avg tool calls per scenario | {summary['avg_tool_calls']} |",
        f"| Latency mean / p50 / p95 | {summary['latency_ms_mean']} / {summary['latency_ms_p50']} / {summary['latency_ms_p95']} ms |",
        f"| Cost | ${summary['total_cost_usd']:.4f} total, ${summary['avg_cost_usd']:.5f} per scenario "
        f"({summary['prompt_tokens']} prompt + {summary['completion_tokens']} completion tokens) |",
        "", "| # | Request | City | Result | Calls | ms | Notes |", "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        md.append(f"| {r['label']} | {r['text'][:60]} | {r['city']} | {'✅' if r['success'] else '❌'} | {r['tool_calls']} | {r['latency_ms']:.0f} | "
                  f"{'; '.join(r['failures'] + r['violations']) or r['outcome']} |")
    return {"summary": summary, "markdown": "\n".join(md) + "\n"}


if __name__ == "__main__":
    t0 = time.time()
    code = main()
    print(f"(done in {time.time() - t0:.1f}s)")
    sys.exit(code)
