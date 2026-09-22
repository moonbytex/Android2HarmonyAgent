"""Summarize a research run from _runs/{run_id}/events.jsonl and metrics.json."""

import argparse
import csv
import sys
from pathlib import Path
from typing import Optional

from runtime.events import iter_events
from runtime.run_store import RunStore


def _latest_run(work_dir: Path) -> Optional[Path]:
    root = work_dir / "_runs"
    if not root.exists():
        return None
    runs = sorted((p for p in root.iterdir() if p.is_dir()), reverse=True)
    return runs[0] if runs else None


def _is_leaf_metrics(obj) -> bool:
    return isinstance(obj, dict) and "llm_rounds" in obj


def _metric_fields(bucket: dict) -> dict:
    return {
        "llm_rounds": bucket.get("llm_rounds", 0),
        "tool_calls": bucket.get("tool_calls", 0),
        "context_tokens": bucket.get("context_tokens", 0),
        "output_tokens": bucket.get("output_tokens", 0),
        "reasoning_tokens": bucket.get("reasoning_tokens", 0),
        "wall_ms": bucket.get("wall_ms", 0),
    }


def iter_metric_rows(metrics: dict):
    """Flatten metrics.json into rows: agent totals, per-version, per-case, per-image."""
    for name, bucket in sorted((metrics.get("agents") or {}).items()):
        if _is_leaf_metrics(bucket):
            yield {"scope": "agent", "agent": name, "version": "", "case": "", **_metric_fields(bucket)}
    for ver, agents in sorted((metrics.get("versions") or {}).items()):
        if not isinstance(agents, dict):
            continue
        for name, payload in sorted(agents.items()):
            if _is_leaf_metrics(payload):
                yield {
                    "scope": "version",
                    "agent": name,
                    "version": ver,
                    "case": "",
                    **_metric_fields(payload),
                }
            elif isinstance(payload, dict):
                for case, bucket in sorted(payload.items()):
                    if _is_leaf_metrics(bucket):
                        yield {
                            "scope": "case",
                            "agent": name,
                            "version": ver,
                            "case": case,
                            **_metric_fields(bucket),
                        }
    for stem, bucket in sorted((metrics.get("image_intros") or {}).items()):
        if _is_leaf_metrics(bucket):
            yield {
                "scope": "image",
                "agent": "image_intro",
                "version": "",
                "case": stem,
                **_metric_fields(bucket),
            }


def analyze(run_dir: Path) -> dict:
    store = RunStore.load(run_dir)
    metrics = store.load_metrics()
    versions = {}
    for rec in iter_events(store.events_path):
        ev = rec.get("event")
        ver = rec.get("version")
        if ev == "version_started" and ver:
            versions.setdefault(ver, {})["started"] = rec.get("ts")
        elif ev in ("version_completed", "version_skipped") and ver:
            versions.setdefault(ver, {})["ended"] = rec.get("ts")
            versions[ver]["status"] = "skipped" if ev == "version_skipped" else "completed"
    return {
        "run_id": store.run_id,
        "manifest": store.read_json(store.manifest_path, {}),
        "state": store.load_state(),
        "agents": metrics.get("agents") or {},
        "version_metrics": metrics.get("versions") or {},
        "image_intros": metrics.get("image_intros") or {},
        "metrics": metrics,
        "versions": versions,
    }


def _print_metric_row(label: str, bucket: dict):
    print(
        f"{label:<28} {bucket.get('llm_rounds', 0):6d} {bucket.get('tool_calls', 0):7d} "
        f"{bucket.get('context_tokens', 0):10d} {bucket.get('output_tokens', 0):10d} "
        f"{bucket.get('reasoning_tokens', 0):10d} {bucket.get('wall_ms', 0)/1000:9.1f}"
    )


def print_report(data: dict):
    print(f"run_id: {data.get('run_id')}")
    manifest = data.get("manifest") or {}
    print(f"command: {manifest.get('command')}  model: {manifest.get('model')}")
    print(f"status: {(data.get('state') or {}).get('status')}")
    print()
    print("agent                        rounds   tools    context     output  reasoning     wall_s")
    print("-" * 96)
    for name, bucket in sorted((data.get("agents") or {}).items()):
        if _is_leaf_metrics(bucket):
            _print_metric_row(name, bucket)

    version_metrics = data.get("version_metrics") or {}
    if version_metrics:
        print()
        print("by version")
        print("-" * 96)
        for ver, agents in sorted(version_metrics.items()):
            if not isinstance(agents, dict):
                continue
            print(f"  {ver}")
            for name, payload in sorted(agents.items()):
                if _is_leaf_metrics(payload):
                    _print_metric_row(f"    {name}", payload)
                elif isinstance(payload, dict):
                    for case, bucket in sorted(payload.items()):
                        if _is_leaf_metrics(bucket):
                            _print_metric_row(f"    {name}/{case}", bucket)

    intros = data.get("image_intros") or {}
    if intros:
        print()
        print("image_intro")
        print("-" * 96)
        for stem, bucket in sorted(intros.items()):
            if _is_leaf_metrics(bucket):
                _print_metric_row(stem, bucket)

    print()
    print("version    status")
    for ver, info in (data.get("versions") or {}).items():
        print(f"{ver:<10} {info.get('status', '')}")


def write_csv(data: dict, path: Path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "scope", "agent", "version", "case",
            "llm_rounds", "tool_calls",
            "context_tokens", "output_tokens", "reasoning_tokens", "wall_ms",
        ])
        for row in iter_metric_rows(data.get("metrics") or {}):
            w.writerow([
                row["scope"],
                row["agent"],
                row["version"],
                row["case"],
                row["llm_rounds"],
                row["tool_calls"],
                row["context_tokens"],
                row["output_tokens"],
                row["reasoning_tokens"],
                row["wall_ms"],
            ])


def main():
    parser = argparse.ArgumentParser(description="Analyze an Android2HarmonyAgent run")
    parser.add_argument("--work-dir", default=".", help="Project work directory")
    parser.add_argument("--run-id", default=None, help="Run id under _runs/; default latest")
    parser.add_argument("--csv", default=None, help="Optional CSV output path")
    args = parser.parse_args()
    work = Path(args.work_dir).resolve()
    if args.run_id:
        run_dir = work / "_runs" / args.run_id
    else:
        run_dir = _latest_run(work)
    if run_dir is None or not Path(run_dir).exists():
        print("No run directory found.", file=sys.stderr)
        sys.exit(1)
    data = analyze(Path(run_dir))
    print_report(data)
    if args.csv:
        write_csv(data, Path(args.csv))
        print(f"\nCSV written to {args.csv}")


if __name__ == "__main__":
    main()
