"""Count total output / context tokens of a translation run directly from agents/**/spans.jsonl.

metrics.json is cumulative and may contain rounds from interrupted sessions; this script
ignores it and sums every `llm_round` span under `_runs/{run_id}/agents/`.

Definitions (per LLM round, from API `usage`):
  output    = completion_tokens   (includes reasoning)
  reasoning = reasoning_tokens
  prompt    = prompt_tokens       (context sent to the model in that round)
  total     = output + prompt     ("total context tokens" consumed across the run)
  peak_ctx  = max total_tokens within one agent session (round counter reset => new session)

Usage:
  python scripts/count_tokens.py                                 # every run under examples/
  python scripts/count_tokens.py --work-dir examples/Landing     # all runs of one project
  python scripts/count_tokens.py --work-dir examples/Landing --run-id 20261013_012156 --detail
  python scripts/count_tokens.py --csv tokens.csv
"""

import argparse
import csv
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FIELDS = ("rounds", "output", "reasoning", "prompt", "total", "peak_ctx")


def _empty() -> dict:
    return {k: 0 for k in FIELDS}


def _read_jsonl(path: Path):
    bad = 0
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1
    return rows, bad


def count_spans(path: Path) -> tuple:
    rows, bad = _read_jsonl(path)
    stats = _empty()
    session_peak = 0
    prev_round = 0
    for r in rows:
        if r.get("type") != "llm_round":
            continue
        rnd = int(r.get("round") or 0)
        if rnd <= prev_round:  # restarted agent session in the same file
            stats["peak_ctx"] += session_peak
            session_peak = 0
        prev_round = rnd
        u = r.get("usage") or {}
        out = int(u.get("completion_tokens") or 0) or int(r.get("output_tokens") or 0)
        reasoning = int(u.get("reasoning_tokens") or 0) or int(r.get("reasoning_tokens") or 0)
        prompt = int(u.get("prompt_tokens") or 0)
        total = int(u.get("total_tokens") or 0) or (prompt + out)
        stats["rounds"] += 1
        stats["output"] += out
        stats["reasoning"] += reasoning
        stats["prompt"] += prompt
        stats["total"] += prompt + out
        session_peak = max(session_peak, total)
    stats["peak_ctx"] += session_peak
    return stats, bad


def _add(dst: dict, src: dict):
    for k in FIELDS:
        dst[k] += src[k]


def analyze_run(run_dir: Path) -> dict:
    agents_dir = run_dir / "agents"
    manifest = {}
    mpath = run_dir / "manifest.json"
    if mpath.exists():
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    per_agent: dict = {}
    per_leaf: list = []
    total = _empty()
    bad_lines = 0
    for spans in sorted(agents_dir.rglob("spans.jsonl")):
        rel = spans.parent.relative_to(agents_dir).parts
        agent = rel[0]
        stats, bad = count_spans(spans)
        bad_lines += bad
        per_leaf.append(("/".join(rel), stats))
        _add(per_agent.setdefault(agent, _empty()), stats)
        _add(total, stats)
    missing = [
        str(p.parent.relative_to(agents_dir))
        for p in agents_dir.rglob("messages.jsonl")
        if not (p.parent / "spans.jsonl").exists()
    ]
    return {
        "project": run_dir.parent.parent.name,
        "run_id": run_dir.name,
        "model": manifest.get("model", ""),
        "status": manifest.get("status", ""),
        "agents": per_agent,
        "leaves": per_leaf,
        "total": total,
        "bad_lines": bad_lines,
        "missing_spans": missing,
    }


def _fmt_row(label: str, s: dict, width: int = 40) -> str:
    return (
        f"{label:<{width}} {s['rounds']:>7} {s['output']:>13,} {s['reasoning']:>13,} "
        f"{s['prompt']:>15,} {s['total']:>15,} {s['peak_ctx']:>13,}"
    )


HEADER = (
    f"{'':<40} {'rounds':>7} {'output':>13} {'reasoning':>13} "
    f"{'prompt(ctx)':>15} {'prompt+output':>15} {'sum_peak_ctx':>13}"
)


def print_run(res: dict, detail: bool):
    print(f"\n=== {res['project']} / {res['run_id']}  model={res['model']}  status={res['status']} ===")
    print(HEADER)
    print("-" * len(HEADER))
    for agent, s in sorted(res["agents"].items()):
        print(_fmt_row(agent, s))
        if detail:
            for name, ls in res["leaves"]:
                if name.split("/")[0] == agent and name != agent:
                    print(_fmt_row("  " + name, ls))
    print("-" * len(HEADER))
    print(_fmt_row("TOTAL", res["total"]))
    if res["bad_lines"]:
        print(f"  [warn] {res['bad_lines']} unparsable span lines skipped")
    if res["missing_spans"]:
        print(f"  [warn] messages.jsonl without spans.jsonl: {res['missing_spans']}")


def find_runs(work_dir: Path, run_id: str = None) -> list:
    if (work_dir / "_runs").is_dir():
        roots = [work_dir / "_runs"]
    else:  # treat as examples/ root
        roots = sorted(p / "_runs" for p in work_dir.iterdir() if (p / "_runs").is_dir())
    runs = []
    for root in roots:
        for p in sorted(root.iterdir()):
            if p.is_dir() and (p / "agents").is_dir() and (run_id is None or p.name == run_id):
                runs.append(p)
    return runs


def main():
    parser = argparse.ArgumentParser(description="Count tokens from agents/**/spans.jsonl")
    parser.add_argument("--work-dir", default=str(PROJECT_ROOT / "examples"),
                        help="Project dir (has _runs/) or examples root; default examples/")
    parser.add_argument("--run-id", default=None, help="Only this run id")
    parser.add_argument("--detail", action="store_true", help="Show per version / case rows")
    parser.add_argument("--csv", default=None, help="Write per-agent rows to CSV")
    args = parser.parse_args()

    runs = find_runs(Path(args.work_dir).resolve(), args.run_id)
    if not runs:
        print("No run directory found.", file=sys.stderr)
        sys.exit(1)
    results = [analyze_run(r) for r in runs]
    for res in results:
        print_run(res, args.detail)

    if len(results) > 1:
        print("\n=== Summary ===")
        print(HEADER)
        print("-" * len(HEADER))
        for res in results:
            print(_fmt_row(f"{res['project']}/{res['run_id']}", res["total"]))

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["project", "run_id", "model", "agent", *FIELDS])
            for res in results:
                for agent, s in sorted(res["agents"].items()):
                    w.writerow([res["project"], res["run_id"], res["model"], agent, *(s[k] for k in FIELDS)])
                w.writerow([res["project"], res["run_id"], res["model"], "TOTAL",
                            *(res["total"][k] for k in FIELDS)])
        print(f"\nCSV written to {args.csv}")


if __name__ == "__main__":
    main()
