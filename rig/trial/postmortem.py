"""
Post-mortem capture — auto-captures trial metadata after completion/failure.

Collects (best-effort — never fails if a source is unavailable):
  - Training log tail (last N lines)
  - W&B run summary (via API)
  - Cost estimate (runtime x $/hr)
  - Exit code and failure classification
  - Env snapshot (versions, git commit)

Outputs a structured dict that can be:
  - Saved to runs/{trial_id}/postmortem.json
  - Used to update trial result and status
  - Printed as a human-readable summary

Generalized from discord-bitnews/src/postmortem.py.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from rig.failure.taxonomy import FailureType


LOG_TAIL_LINES = 100


# ============================================================
# Data collection (all best-effort)
# ============================================================

def collect_log_tail(
    log_file: str | Path | None = None,
    search_paths: list[str] | None = None,
    n_lines: int = LOG_TAIL_LINES,
) -> list[str]:
    """Read last N lines from training log.

    Searches common locations if log_file is not specified.
    Returns empty list if no log found.
    """
    if log_file and Path(log_file).exists():
        pass
    elif search_paths:
        for candidate in search_paths:
            if Path(candidate).exists():
                log_file = candidate
                break
    else:
        # Default search paths
        for candidate in ["/data/training.log", "training.log", "/tmp/training.log"]:
            if Path(candidate).exists():
                log_file = candidate
                break

    if not log_file or not Path(log_file).exists():
        return []

    try:
        with open(log_file, "r", errors="replace") as f:
            lines = f.readlines()
        return [line.rstrip() for line in lines[-n_lines:]]
    except Exception as e:
        return [f"[ERROR reading log: {e}]"]


def detect_failure_reason(exit_code: int, log_lines: list[str]) -> str:
    """Classify failure from exit code and log tail.

    Returns a FailureType value string or 'success'.
    """
    if exit_code == 0:
        return "success"

    tail_text = "\n".join(log_lines[-30:]) if log_lines else ""
    tail_lower = tail_text.lower()

    patterns: list[tuple[str, str]] = [
        ("cuda out of memory", FailureType.OOM.value),
        ("outofmemoryerror", FailureType.OOM.value),
        ("nccl", FailureType.NCCL_TIMEOUT.value),
        ("ncclinternalerror", FailureType.NCCL_TIMEOUT.value),
        ("no space left on device", FailureType.DISK_FULL.value),
        ("disk", FailureType.DISK_FULL.value),
        ("connection reset", FailureType.SSH_CONNECT.value),
        ("broken pipe", FailureType.SSH_CONNECT.value),
        ("keyboardinterrupt", "user_interrupt"),
        ("nan", FailureType.NAN_LOSS.value),
        ("diverge", FailureType.NAN_LOSS.value),
    ]

    for pattern, failure_type in patterns:
        if pattern in tail_lower:
            return failure_type

    return FailureType.UNKNOWN_CRASH.value


def auto_capture_if_ops_friction(
    failure_type: str,
    backend: str = "",
    trial_id: str = "",
    instance_id: str = "",
    evidence_text: str = "",
) -> str | None:
    """Auto-capture ops-fix memo if this is an infrastructure friction failure.

    Call this ONLY after final failure classification, after all retries
    are exhausted. Never during intermediate retry attempts.

    Returns memo path if captured, None if not an ops-friction type.
    """
    try:
        from rig.trial.ops_friction import capture_ops_friction
        return capture_ops_friction(
            friction_type=failure_type,
            backend=backend,
            trial_id=trial_id,
            instance_id=instance_id,
            evidence_text=evidence_text,
        )
    except Exception as e:
        # Auto-capture failure should never block the main collect flow
        print(f"[ops-friction] Auto-capture failed (non-fatal): {e}")
        return None


def estimate_cost(
    wall_time_hours: float | None = None,
    dph: float | None = None,
    max_hours: float | None = None,
) -> dict[str, Any]:
    """Estimate run cost from runtime and $/hr.

    Args:
        wall_time_hours: Actual runtime in hours (from W&B or timer).
        dph: Cost per hour ($/hr).
        max_hours: Budget cap (used as upper bound if wall_time unknown).
    """
    dph = dph or 0.0

    if wall_time_hours is not None:
        return {
            "dph": dph,
            "hours": round(wall_time_hours, 2),
            "estimated_cost_usd": round(dph * wall_time_hours, 2),
            "source": "actual_runtime",
        }
    elif max_hours is not None:
        return {
            "dph": dph,
            "hours": max_hours,
            "estimated_cost_usd": round(dph * max_hours, 2),
            "source": "max_hours_upper_bound",
        }
    else:
        return {
            "dph": dph,
            "hours": None,
            "estimated_cost_usd": None,
            "source": "unknown",
        }


# ============================================================
# Postmortem builder
# ============================================================

def build_postmortem(
    trial_id: str,
    exit_code: int = 0,
    log_lines: list[str] | None = None,
    wandb_summary: dict[str, Any] | None = None,
    cost: dict[str, Any] | None = None,
    failure_reason: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a complete postmortem data structure.

    Args:
        trial_id: Trial identifier.
        exit_code: Process exit code (0 = success).
        log_lines: Training log tail (from collect_log_tail).
        wandb_summary: W&B run summary dict (if available).
        cost: Cost estimate dict (from estimate_cost).
        failure_reason: Override failure classification.
        extra: Additional fields to include.

    Returns:
        Postmortem dict ready for JSON serialization.
    """
    log_lines = log_lines or []

    if failure_reason is None:
        failure_reason = detect_failure_reason(exit_code, log_lines)

    pm: dict[str, Any] = {
        "_schema": "Postmortem",
        "_schema_version": "1",
        "trial_id": trial_id,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "exit_code": exit_code,
        "failure_reason": failure_reason,
        "cost": cost or {},
    }

    # W&B highlights
    if wandb_summary:
        pm["wandb_summary"] = {
            k: v for k, v in wandb_summary.items()
            if isinstance(v, (str, int, float, bool, type(None)))
        }

    # Log tail
    if log_lines:
        pm["log_tail"] = log_lines[-20:]
        pm["log_lines_captured"] = len(log_lines)

    # Extra fields
    if extra:
        pm.update(extra)

    return pm


def print_postmortem_summary(pm: dict[str, Any]) -> None:
    """Print human-readable postmortem summary to stdout."""
    print()
    print("=" * 60)
    print("  POST-MORTEM")
    print("=" * 60)
    print(f"  Trial:    {pm.get('trial_id', '?')}")
    print(f"  Exit:     {pm.get('exit_code', '?')} ({pm.get('failure_reason', '?')})")

    cost = pm.get("cost", {})
    if cost.get("estimated_cost_usd"):
        print(f"  Cost:     ${cost['estimated_cost_usd']:.2f} "
              f"({cost.get('hours', '?')}h @ ${cost.get('dph', '?')}/hr)")

    ws = pm.get("wandb_summary", {})
    if ws:
        for key in ["best_eval_kl", "final_val_loss", "mean_reward", "total_steps"]:
            if key in ws:
                print(f"  {key}: {ws[key]}")

    if pm.get("log_tail"):
        print(f"\n  Last 5 log lines:")
        for line in pm["log_tail"][-5:]:
            print(f"    {line}")

    print("=" * 60)
