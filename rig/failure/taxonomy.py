"""
Failure taxonomy — structured failure types with retry policy.

Failure types are hierarchical:
  INFRA_FAIL  — never started training (instance/setup/network)
  FAILED      — training started but crashed (OOM/NCCL/NaN/preempted)
  NO_EVAL     — training completed but eval failed
  PARTIAL     — training completed with partial results

HPO signal rules:
  INFRA_FAIL and PREEMPTED are excluded from HPO (noise, not signal).
  OOM and NAN_LOSS are included (objective=inf) because they're param-dependent.

See: docs/re-architecture-spec.md §13
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class FailureType(str, Enum):
    """Hierarchical failure taxonomy."""

    # INFRA_FAIL — never started training
    INSTANCE_LAUNCH = "INSTANCE_LAUNCH"
    SSH_CONNECT = "SSH_CONNECT"
    UPLOAD_FAIL = "UPLOAD_FAIL"
    SETUP_FAIL = "SETUP_FAIL"
    GPU_UNAVAILABLE = "GPU_UNAVAILABLE"
    TIMEOUT_SETUP = "TIMEOUT_SETUP"

    # FAILED — training started but crashed
    OOM = "OOM"
    NCCL_TIMEOUT = "NCCL_TIMEOUT"
    NAN_LOSS = "NAN_LOSS"
    CUDA_ERROR = "CUDA_ERROR"
    PREEMPTED = "PREEMPTED"
    DISK_FULL = "DISK_FULL"
    TIMEOUT_TRAINING = "TIMEOUT_TRAINING"
    UNKNOWN_CRASH = "UNKNOWN_CRASH"

    # NO_EVAL — training completed but eval failed
    EVAL_CRASH = "EVAL_CRASH"
    EVAL_TIMEOUT = "EVAL_TIMEOUT"
    EVAL_INVALID = "EVAL_INVALID"

    # PARTIAL — training completed with partial results
    EARLY_STOP = "EARLY_STOP"
    CHECKPOINT_ONLY = "CHECKPOINT_ONLY"
    EVAL_PARTIAL = "EVAL_PARTIAL"

    # RL-specific
    ROLLOUT_CRASH = "ROLLOUT_CRASH"
    REWARD_CRASH = "REWARD_CRASH"
    POLICY_DIVERGED = "POLICY_DIVERGED"
    CHECKPOINT_CORRUPT = "CHECKPOINT_CORRUPT"


# Classification: which TrialState does each failure map to?
FAILURE_TO_STATE: dict[FailureType, str] = {
    # INFRA_FAIL
    FailureType.INSTANCE_LAUNCH: "INFRA_FAIL",
    FailureType.SSH_CONNECT: "INFRA_FAIL",
    FailureType.UPLOAD_FAIL: "INFRA_FAIL",
    FailureType.SETUP_FAIL: "INFRA_FAIL",
    FailureType.GPU_UNAVAILABLE: "INFRA_FAIL",
    FailureType.TIMEOUT_SETUP: "INFRA_FAIL",
    # FAILED
    FailureType.OOM: "FAILED",
    FailureType.NCCL_TIMEOUT: "FAILED",
    FailureType.NAN_LOSS: "FAILED",
    FailureType.CUDA_ERROR: "FAILED",
    FailureType.PREEMPTED: "FAILED",
    FailureType.DISK_FULL: "FAILED",
    FailureType.TIMEOUT_TRAINING: "FAILED",
    FailureType.UNKNOWN_CRASH: "FAILED",
    # NO_EVAL
    FailureType.EVAL_CRASH: "NO_EVAL",
    FailureType.EVAL_TIMEOUT: "NO_EVAL",
    FailureType.EVAL_INVALID: "NO_EVAL",
    # PARTIAL_SUCCESS
    FailureType.EARLY_STOP: "PARTIAL_SUCCESS",
    FailureType.CHECKPOINT_ONLY: "PARTIAL_SUCCESS",
    FailureType.EVAL_PARTIAL: "PARTIAL_SUCCESS",
    # RL-specific (map to FAILED)
    FailureType.ROLLOUT_CRASH: "FAILED",
    FailureType.REWARD_CRASH: "FAILED",
    FailureType.POLICY_DIVERGED: "PARTIAL_SUCCESS",
    FailureType.CHECKPOINT_CORRUPT: "FAILED",
}

# Which failures are included in HPO signal?
HPO_SIGNAL_INCLUDED: set[FailureType] = {
    FailureType.OOM,            # param-dependent — HPO should avoid this region
    FailureType.NAN_LOSS,       # param-dependent
    FailureType.EARLY_STOP,     # partial information is better than none
    FailureType.POLICY_DIVERGED,
}

HPO_SIGNAL_EXCLUDED: set[FailureType] = {
    FailureType.INSTANCE_LAUNCH,
    FailureType.SSH_CONNECT,
    FailureType.UPLOAD_FAIL,
    FailureType.SETUP_FAIL,
    FailureType.GPU_UNAVAILABLE,
    FailureType.TIMEOUT_SETUP,
    FailureType.PREEMPTED,
    FailureType.CUDA_ERROR,
    FailureType.NCCL_TIMEOUT,
    FailureType.DISK_FULL,
    FailureType.UNKNOWN_CRASH,
    FailureType.EVAL_CRASH,
    FailureType.EVAL_TIMEOUT,
    FailureType.EVAL_INVALID,
    FailureType.ROLLOUT_CRASH,
    FailureType.REWARD_CRASH,
    FailureType.CHECKPOINT_CORRUPT,
    FailureType.TIMEOUT_TRAINING,
    FailureType.CHECKPOINT_ONLY,
    FailureType.EVAL_PARTIAL,
}


@dataclass
class RetryPolicy:
    """Retry policy for a failure type."""
    failure_type: FailureType
    retryable: bool
    max_retries: int
    strategy: str                       # "exponential_backoff", "new_instance", "same_instance", "none"
    notes: str = ""


RETRY_POLICIES: list[RetryPolicy] = [
    RetryPolicy(FailureType.INSTANCE_LAUNCH, True, 3, "exponential_backoff", "Try different instance"),
    RetryPolicy(FailureType.SSH_CONNECT, True, 2, "same_instance", "Retry same, then new instance"),
    RetryPolicy(FailureType.UPLOAD_FAIL, True, 2, "same_instance"),
    RetryPolicy(FailureType.SETUP_FAIL, False, 0, "none", "Likely dependency issue — needs investigation"),
    RetryPolicy(FailureType.GPU_UNAVAILABLE, True, 3, "exponential_backoff", "Wait and retry or different GPU type"),
    RetryPolicy(FailureType.TIMEOUT_SETUP, True, 1, "new_instance"),
    RetryPolicy(FailureType.OOM, False, 0, "none", "Need config change (smaller batch, fewer GPUs)"),
    RetryPolicy(FailureType.NCCL_TIMEOUT, True, 1, "same_instance", "Transient — retry once"),
    RetryPolicy(FailureType.NAN_LOSS, False, 0, "none", "Need config change (lower lr, different init)"),
    RetryPolicy(FailureType.CUDA_ERROR, True, 1, "new_instance", "Hardware fault — try different machine"),
    RetryPolicy(FailureType.PREEMPTED, True, 2, "new_instance", "Resume from last checkpoint"),
    RetryPolicy(FailureType.DISK_FULL, False, 0, "none", "Need more disk or fewer checkpoints"),
    RetryPolicy(FailureType.TIMEOUT_TRAINING, False, 0, "none", "Need config change (fewer steps or faster GPU)"),
    RetryPolicy(FailureType.UNKNOWN_CRASH, True, 1, "new_instance", "Retry once to distinguish transient vs systemic"),
    RetryPolicy(FailureType.EVAL_CRASH, True, 1, "same_instance"),
    RetryPolicy(FailureType.EVAL_TIMEOUT, True, 1, "same_instance"),
    RetryPolicy(FailureType.EVAL_INVALID, False, 0, "none", "Eval produced NaN/invalid — investigate"),
    RetryPolicy(FailureType.EARLY_STOP, False, 0, "none", "Expected behavior — not an error"),
    RetryPolicy(FailureType.CHECKPOINT_ONLY, True, 1, "same_instance", "Retry upload"),
    RetryPolicy(FailureType.EVAL_PARTIAL, True, 1, "same_instance"),
    RetryPolicy(FailureType.ROLLOUT_CRASH, True, 1, "same_instance", "Retry rollout phase only"),
    RetryPolicy(FailureType.REWARD_CRASH, True, 1, "same_instance", "Retry with smaller batch"),
    RetryPolicy(FailureType.POLICY_DIVERGED, False, 0, "none", "Early stop, log as PARTIAL_SUCCESS"),
    RetryPolicy(FailureType.CHECKPOINT_CORRUPT, True, 1, "same_instance", "Retry from last good checkpoint"),
]


def get_retry_policy(failure_type: FailureType) -> RetryPolicy:
    """Get the retry policy for a failure type."""
    for policy in RETRY_POLICIES:
        if policy.failure_type == failure_type:
            return policy
    return RetryPolicy(failure_type, False, 0, "none", "No policy defined")


def is_hpo_signal(failure_type: FailureType) -> bool:
    """Should this failure type's objective be included in HPO optimization?"""
    return failure_type in HPO_SIGNAL_INCLUDED
