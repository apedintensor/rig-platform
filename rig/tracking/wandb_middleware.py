"""
W&B logging middleware — consistent config/summary structure across projects.

This middleware ensures all W&B runs use the nested namespace structure
defined in tracking/schema.py. Training scripts call these helpers instead
of raw wandb.init() / wandb.log().

Role boundaries (from spec §8A):
  W&B owns:  time-series metrics, config comparison, run summary
  W&B does NOT own: artifact lineage, promotion state, canonical result
  Source of truth: runs/{trial_id}/result.json + R2

Usage:
    from rig.tracking.wandb_middleware import init_run, log_metrics, finish_run

    run = init_run(config)          # wandb.init with structured config
    log_metrics({"train/loss": 0.5})  # passthrough to wandb.log
    finish_run(result)              # set summary + finish
"""

from __future__ import annotations

import os
from typing import Any

from rig.trial.schema import TrialConfig, TrialResult


def _try_import_wandb():
    """Import wandb, return None if not available."""
    try:
        import wandb
        return wandb
    except ImportError:
        return None


def build_wandb_config(config: TrialConfig) -> dict[str, Any]:
    """Build nested W&B config from TrialConfig.

    Returns the config dict to pass to wandb.init(config=...).
    Follows the namespace structure from tracking/schema.py.
    """
    wandb_config: dict[str, Any] = {
        "trial": {
            "id": config.trial_id,
            "number": config.trial_number,
            "study": config.study_name,
        },
        "method": {
            "family": config.experiment_family,
        },
        "backend": {
            "name": config.backend,
            "gpu_config": config.gpu_config,
        },
        "hpo": {
            "engine": config.hpo_engine,
            "search_space_id": config.search_space_id,
        },
        "params": config.params,
        "provenance": {
            "git_commit": config.git_commit,
            "project": config.project,
            "schema_version": config._schema_version,
        },
    }
    return wandb_config


def build_wandb_tags(config: TrialConfig) -> list[str]:
    """Build W&B tags from TrialConfig."""
    tags = [config.experiment_family, config.backend]
    if config.study_name:
        tags.append(config.study_name)
    return [t for t in tags if t]


def init_run(
    config: TrialConfig,
    wandb_project: str | None = None,
    extra_config: dict[str, Any] | None = None,
    extra_tags: list[str] | None = None,
    notes: str | None = None,
) -> Any | None:
    """Initialize a W&B run with structured config.

    Args:
        config: TrialConfig to log.
        wandb_project: W&B project name (default: from env or "{project}-distil").
        extra_config: Additional config fields (merged into method namespace).
        extra_tags: Additional tags beyond the auto-generated ones.
        notes: Run notes.

    Returns:
        wandb.Run object, or None if wandb not available.
    """
    wandb = _try_import_wandb()
    if wandb is None:
        return None

    api_key = os.environ.get("WANDB_API_KEY", "")
    if not api_key:
        return None

    # Build config
    wandb_config = build_wandb_config(config)
    if extra_config:
        wandb_config["method"].update(extra_config)

    # Build tags
    tags = build_wandb_tags(config)
    if extra_tags:
        tags.extend(extra_tags)

    # Project name
    if wandb_project is None:
        wandb_project = f"{config.project}-distil" if config.project else "rig-experiments"

    run = wandb.init(
        project=wandb_project,
        name=config.trial_id,
        config=wandb_config,
        tags=tags,
        notes=notes,
    )
    return run


def log_metrics(metrics: dict[str, Any], step: int | None = None) -> None:
    """Log metrics to the active W&B run.

    Passthrough to wandb.log(). Safe to call if wandb not initialized.
    """
    wandb = _try_import_wandb()
    if wandb is None or wandb.run is None:
        return
    wandb.log(metrics, step=step)


def set_summary(result: TrialResult) -> None:
    """Set W&B run summary from TrialResult.

    Called at run completion to set sortable/queryable summary fields.
    """
    wandb = _try_import_wandb()
    if wandb is None or wandb.run is None:
        return

    wandb.run.summary["objective"] = result.objective
    wandb.run.summary["objective_direction"] = result.objective_direction
    wandb.run.summary["trial_state"] = result.trial_state
    wandb.run.summary["wall_time_hours"] = result.wall_time_hours
    wandb.run.summary["cost_usd"] = result.cost_usd
    wandb.run.summary["backend"] = result.backend

    # Method-specific metrics (flat, for sortability)
    for k, v in result.metrics.items():
        if isinstance(v, (int, float, str, bool, type(None))):
            wandb.run.summary[k] = v


def finish_run(result: TrialResult | None = None) -> None:
    """Finish the active W&B run, optionally setting summary from result.

    Safe to call if wandb not initialized.
    """
    wandb = _try_import_wandb()
    if wandb is None or wandb.run is None:
        return

    if result is not None:
        set_summary(result)

    wandb.finish()
