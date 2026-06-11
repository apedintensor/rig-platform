"""
W&B query CLI — cross-project experiment analysis.

Usage:
    python -m rig.tracking.wandb_query --project myteam/my-project
    python -m rig.tracking.wandb_query --project myteam/my-project --best
    python -m rig.tracking.wandb_query --project myteam/my-project --compare
    python -m rig.tracking.wandb_query --project myteam/my-project --compare --tag h6
    python -m rig.tracking.wandb_query --project myteam/my-project --suggest
    python -m rig.tracking.wandb_query --project myteam/my-project --json

Generalized from discord-bitnews/src/wandb_query.py.
Works with any project that follows the rig W&B schema (nested namespaces).
Also backwards-compatible with flat-config legacy runs.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any


def _load_env(env_file: str | None = None) -> None:
    """Load .env file into os.environ."""
    if env_file is None:
        # Try common locations
        for candidate in [".env", "../.env"]:
            if os.path.exists(candidate):
                env_file = candidate
                break
    if env_file and os.path.exists(env_file):
        with open(env_file) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k, v)


def _get_runs(project: str, filters: dict | None = None) -> list:
    import wandb
    api = wandb.Api()
    return list(api.runs(project, filters=filters or {}))


def _fmt(val: Any, fmt: str = ".4f") -> str:
    if isinstance(val, (int, float)):
        return f"{val:{fmt}}"
    return "--"


def _get_objective(summary: dict) -> float | None:
    """Extract objective value from summary — handles both rig and legacy schemas."""
    # rig schema
    obj = summary.get("objective")
    if isinstance(obj, (int, float)):
        return obj
    # Legacy: best_eval_kl
    kl = summary.get("best_eval_kl")
    if isinstance(kl, (int, float)):
        return kl
    # Legacy: holdout_kl
    kl = summary.get("eval/holdout_kl")
    if isinstance(kl, (int, float)):
        return kl
    return None


def _get_lr(config: dict) -> Any:
    """Extract learning rate from config — handles both schemas."""
    # rig nested
    params = config.get("params", {})
    if isinstance(params, dict) and "lr" in params:
        return params["lr"]
    if isinstance(params, dict) and "learning_rate" in params:
        return params["learning_rate"]
    # Legacy flat
    return config.get("learning_rate", config.get("lr"))


def _filter_runs(runs: list, tag: str | None = None, hypothesis: str | None = None) -> list:
    filtered = runs
    if tag:
        filtered = [r for r in filtered if tag in (r.tags or [])]
    if hypothesis:
        filtered = [r for r in filtered
                     if hypothesis in (r.tags or [])
                     or hypothesis.lower() in (r.name or "").lower()]
    return filtered


# ============================================================
# Commands
# ============================================================

def cmd_list(project: str, **fkw: Any) -> None:
    runs = _filter_runs(_get_runs(project), **fkw)
    if not runs:
        print("No runs found.")
        return

    print(f"\n  {'Name':<40} {'State':<10} {'Objective':>10} {'LR':>10} {'Tags'}")
    print(f"  {'-'*40} {'-'*10} {'-'*10} {'-'*10} {'-'*20}")
    for r in sorted(runs, key=lambda x: x.created_at):
        obj = _get_objective(r.summary)
        lr = _get_lr(r.config)
        tags = ", ".join(r.tags) if r.tags else ""
        print(f"  {r.name:<40} {r.state:<10} {_fmt(obj):>10} {_fmt(lr, '.1e'):>10} {tags}")
    print()


def cmd_best(project: str, **fkw: Any) -> None:
    runs = _filter_runs(_get_runs(project, filters={"state": "finished"}), **fkw)
    best = None
    best_obj = float("inf")
    for r in runs:
        obj = _get_objective(r.summary)
        if obj is not None and obj < best_obj:
            best_obj = obj
            best = r

    if best is None:
        print("No finished runs with objective found.")
        return

    print(f"\n  Best run: {best.name}")
    print(f"  {'-'*40}")
    print(f"  URL:       {best.url}")
    print(f"  Objective: {best_obj:.6f}")
    print(f"  LR:        {_fmt(_get_lr(best.config), '.1e')}")
    print(f"  Tags:      {', '.join(best.tags) if best.tags else '(none)'}")
    print(f"  Notes:     {best.notes or '(none)'}")
    print()


def cmd_compare(project: str, **fkw: Any) -> None:
    runs = _filter_runs(_get_runs(project, filters={"state": "finished"}), **fkw)
    if not runs:
        print("No finished runs matching filters.")
        return

    sorted_runs = sorted(runs, key=lambda r: _get_objective(r.summary) or float("inf"))

    print(f"\n  {'#':>3} {'Name':<35} {'Objective':>10} {'LR':>10} {'Steps':>6} {'Time':>7}")
    print(f"  {'-'*3} {'-'*35} {'-'*10} {'-'*10} {'-'*6} {'-'*7}")

    for i, r in enumerate(sorted_runs, 1):
        obj = _get_objective(r.summary)
        lr = _get_lr(r.config)
        steps = r.summary.get("total_steps", r.summary.get("_step", "--"))
        hours = _fmt(r.summary.get("wall_time_hours", r.summary.get("total_time_hours")), ".1f")
        print(f"  {i:>3} {r.name:<35} {_fmt(obj):>10} {_fmt(lr, '.1e'):>10} {str(steps):>6} {hours:>6}h")

    objs = [_get_objective(r.summary) for r in sorted_runs if _get_objective(r.summary) is not None]
    if objs:
        print(f"\n  {len(sorted_runs)} runs | Best: {min(objs):.4f} | Worst: {max(objs):.4f}")
    print()


def cmd_suggest(project: str) -> None:
    runs = _get_runs(project, filters={"state": "finished"})
    results = []
    for r in runs:
        obj = _get_objective(r.summary)
        if obj is not None and obj < float("inf"):
            results.append({"name": r.name, "lr": _get_lr(r.config), "objective": obj})

    if not results:
        print("No finished runs with objective found.")
        return

    results.sort(key=lambda x: x["objective"])
    best = results[0]

    print(f"\n  Best: {best['name']} (objective={best['objective']:.4f}, lr={_fmt(best['lr'], '.1e')})")
    print(f"\n  All runs ranked:")
    for i, r in enumerate(results, 1):
        print(f"    {i}. {r['name']}: {r['objective']:.4f} (lr={_fmt(r['lr'], '.1e')})")

    # LR analysis
    lr_best: dict[Any, float] = {}
    for r in results:
        lr = r["lr"]
        if lr not in lr_best or r["objective"] < lr_best[lr]:
            lr_best[lr] = r["objective"]
    if len(lr_best) > 1:
        print(f"\n  LR sweep:")
        for lr, obj in sorted(lr_best.items(), key=lambda x: x[1]):
            print(f"    LR={_fmt(lr, '.1e')}: objective={obj:.4f}")
    print()


def cmd_json(project: str, **fkw: Any) -> None:
    runs = _filter_runs(_get_runs(project, filters={"state": "finished"}), **fkw)
    data = []
    for r in runs:
        entry = {
            "name": r.name,
            "id": r.id,
            "state": r.state,
            "url": r.url,
            "tags": list(r.tags) if r.tags else [],
            "notes": r.notes,
            "config": {k: v for k, v in r.config.items()
                       if isinstance(v, (str, int, float, bool, type(None)))},
            "summary": {k: v for k, v in r.summary.items()
                        if not k.startswith("_") and isinstance(v, (str, int, float, bool, type(None)))},
        }
        data.append(entry)
    print(json.dumps(data, indent=2, default=str))


# ============================================================
# CLI entry point
# ============================================================

def main() -> None:
    _load_env()

    parser = argparse.ArgumentParser(description="rig W&B query — cross-project experiment analysis")
    parser.add_argument("--project", type=str, required=True, help="W&B project (e.g. myteam/my-project)")
    parser.add_argument("--env_file", type=str, default=None, help="Path to .env file")

    # Commands
    parser.add_argument("--best", action="store_true")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--suggest", action="store_true")
    parser.add_argument("--json", action="store_true")

    # Filters
    parser.add_argument("--tag", type=str, default=None)
    parser.add_argument("--hypothesis", type=str, default=None)

    args = parser.parse_args()

    if args.env_file:
        _load_env(args.env_file)

    fkw = {"tag": args.tag, "hypothesis": args.hypothesis}

    if args.json:
        cmd_json(args.project, **fkw)
    elif args.best:
        cmd_best(args.project, **fkw)
    elif args.compare:
        cmd_compare(args.project, **fkw)
    elif args.suggest:
        cmd_suggest(args.project)
    else:
        cmd_list(args.project, **fkw)


if __name__ == "__main__":
    main()
