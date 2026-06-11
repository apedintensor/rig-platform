"""
Run directory management — per-trial truth directories.

Creates and manages:
  runs/{trial_id}/
    config.json              — TrialConfig (serialized)
    result.json              — TrialResult (serialized, written on completion)
    manifest.json            — Execution record with lineage events
    status.json              — Current lifecycle state
    postmortem.json          — Failure/success capture (optional)

These directories are the LOCAL source of truth for trial state.
W&B mirrors a subset for visualization. R2 stores large artifacts.

Generalized from discord-bitnews/src/run_record.py.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from rig.trial.schema import TrialConfig, TrialResult, Execution, Event


def _json_dump(obj: Any, path: Path) -> None:
    """Write dict/dataclass to JSON with consistent formatting."""
    with open(path, "w") as f:
        json.dump(obj, f, indent=2, default=str)


def _json_load(path: Path) -> dict:
    """Load JSON file, return empty dict if missing."""
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return {}


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ============================================================
# Trial ID generation
# ============================================================

def make_trial_id(study_name: str, trial_number: int) -> str:
    """Generate a unique trial ID: {study_name}__trial_{N}__{timestamp}.

    Example: proxy_sweep_v1__trial_003__20260409T120000Z
    """
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return f"{study_name}__trial_{trial_number:03d}__{ts}"


def make_run_id(run_name: str) -> str:
    """Generate a unique run ID for non-HPO runs: {run_name}_{timestamp}.

    Example: h8_80k_lr1e-5_20260407T143052Z
    """
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return f"{run_name}_{ts}"


# ============================================================
# Run directory lifecycle
# ============================================================

def init_run_dir(
    runs_dir: Path,
    trial_id: str,
    config: TrialConfig | None = None,
) -> Path:
    """Create runs/{trial_id}/ and write initial status + config.

    Args:
        runs_dir: Parent directory for all runs (e.g. project_root/runs/)
        trial_id: Unique trial/run identifier
        config: TrialConfig to persist (optional — can be written later)

    Returns:
        Path to the created run directory.
    """
    run_dir = runs_dir / trial_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Write initial status
    status_path = run_dir / "status.json"
    if not status_path.exists():
        _json_dump({
            "trial_id": trial_id,
            "status": "initialized",
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
        }, status_path)

    # Write config if provided
    if config is not None:
        write_config(run_dir, config)

    return run_dir


def write_config(run_dir: Path, config: TrialConfig) -> Path:
    """Write config.json to the run directory."""
    path = run_dir / "config.json"
    _json_dump(asdict(config), path)
    return path


def write_result(run_dir: Path, result: TrialResult) -> Path:
    """Write result.json to the run directory."""
    path = run_dir / "result.json"
    _json_dump(asdict(result), path)
    return path


def write_manifest(
    run_dir: Path,
    execution: Execution,
) -> Path:
    """Write manifest.json with execution record and lineage events."""
    path = run_dir / "manifest.json"
    _json_dump(asdict(execution), path)
    return path


def update_status(
    run_dir: Path,
    status: str,
    extra: dict[str, Any] | None = None,
) -> None:
    """Update status.json with new state."""
    status_path = run_dir / "status.json"
    data = _json_load(status_path)
    data["status"] = status
    data["updated_at"] = _utc_now()
    if extra:
        data.update(extra)
    _json_dump(data, status_path)


def write_postmortem(run_dir: Path, postmortem: dict[str, Any]) -> Path:
    """Write postmortem.json to the run directory."""
    path = run_dir / "postmortem.json"
    _json_dump(postmortem, path)
    return path


# ============================================================
# Reading
# ============================================================

def load_config(run_dir: Path) -> dict:
    """Load config.json from a run directory."""
    return _json_load(run_dir / "config.json")


def load_result(run_dir: Path) -> dict:
    """Load result.json from a run directory."""
    return _json_load(run_dir / "result.json")


def load_status(run_dir: Path) -> dict:
    """Load status.json from a run directory."""
    return _json_load(run_dir / "status.json")


def load_manifest(run_dir: Path) -> dict:
    """Load manifest.json from a run directory."""
    return _json_load(run_dir / "manifest.json")


def list_runs(runs_dir: Path) -> list[Path]:
    """List all run directories, sorted by creation time (newest first)."""
    if not runs_dir.exists():
        return []
    dirs = [d for d in runs_dir.iterdir() if d.is_dir() and (d / "status.json").exists()]
    return sorted(dirs, key=lambda d: d.stat().st_mtime, reverse=True)
