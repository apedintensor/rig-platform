"""
Core data model: Context / Execution / Artifact triad.

Design influence: Vertex AI ML Metadata — graph of typed nodes connected
by producer/consumer events. Adapted for local JSON + R2 (no GRPC server).

Schema versioning:
  Every record includes _schema + _schema_version.
  All fields optional except identity fields.
  Additive changes don't bump version.
  Old records are never migrated — version-aware reading.

See: docs/re-architecture-spec.md §5A, §7, §7A
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ============================================================
# Schema metadata — present on every serialized record
# ============================================================

TRIAL_CONTRACT_SCHEMA = "TrialContract"
TRIAL_CONTRACT_VERSION = "1"


# ============================================================
# Enums
# ============================================================

class TrialState(str, Enum):
    """Trial lifecycle states."""
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    INFRA_FAIL = "INFRA_FAIL"
    NO_EVAL = "NO_EVAL"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    CANCELLED = "CANCELLED"


class ExperimentFamily(str, Enum):
    """Method families — determines which extension fields apply."""
    DISTILLATION = "DISTILLATION"
    SFT = "SFT"
    RL_GRPO = "RL_GRPO"
    RL_DPO = "RL_DPO"
    EVAL_ONLY = "EVAL_ONLY"
    ROLLOUT_GEN = "ROLLOUT_GEN"
    BENCHMARK = "BENCHMARK"
    DATA_GEN = "DATA_GEN"


class ObjectiveDirection(str, Enum):
    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"


class ContextType(str, Enum):
    """Types of grouping contexts."""
    PROJECT = "PROJECT"
    STUDY = "STUDY"
    EXPERIMENT_FAMILY = "EXPERIMENT_FAMILY"
    BENCHMARK_SUITE = "BENCHMARK_SUITE"
    CANDIDATE_SET = "CANDIDATE_SET"


class ExecutionType(str, Enum):
    """Types of tracked compute units."""
    TRAIN = "TRAIN"
    EVAL = "EVAL"
    ROLLOUT = "ROLLOUT"
    BENCHMARK = "BENCHMARK"
    DATA_PREP = "DATA_PREP"
    DEPLOY_CHECK = "DEPLOY_CHECK"
    DEPLOY_GATE = "DEPLOY_GATE"


class EventType(str, Enum):
    """Lineage edge types connecting Executions to Artifacts."""
    INPUT = "INPUT"
    OUTPUT = "OUTPUT"


# ============================================================
# Context — grouping / scoping
# ============================================================

@dataclass
class Context:
    """A named scope that groups related Executions and Artifacts.

    Contexts are lightweight metadata — they don't store data,
    they reference Executions and Artifacts by ID.

    Examples:
      - Project context: groups all work for sn97 or sn120
      - Study context: groups trials in an HPO sweep
      - BenchmarkSuite: groups a fixed eval protocol + its results
    """
    _schema: str = "Context"
    _schema_version: str = "1"

    context_id: str = ""                # globally unique
    context_type: str = ""              # from ContextType
    name: str = ""                      # human-readable
    project: str = ""                   # sn97, sn120, ...
    parent_context_id: str | None = None  # e.g. Study belongs to Project
    created_at: str = ""                # ISO 8601 UTC
    metadata: dict[str, Any] = field(default_factory=dict)

    # References (filled over time)
    execution_ids: list[str] = field(default_factory=list)
    artifact_ids: list[str] = field(default_factory=list)


# ============================================================
# Event — lineage edge
# ============================================================

@dataclass
class Event:
    """An edge in the lineage graph: connects an Execution to an Artifact.

    Stored in manifest.json per Execution.
    """
    execution_id: str = ""
    artifact_id: str = ""
    event_type: str = ""                # INPUT or OUTPUT
    role: str = ""                      # e.g. "training_data", "teacher_model", "best_checkpoint"


# ============================================================
# Execution — tracked unit of compute
# ============================================================

@dataclass
class Execution:
    """A tracked unit of compute that consumes inputs and produces outputs.

    Every training run, eval run, rollout generation, benchmark, data prep
    step, and deploy check is an Execution.
    """
    _schema: str = "Execution"
    _schema_version: str = "1"

    execution_id: str = ""              # globally unique (= trial_id for training)
    execution_type: str = ""            # from ExecutionType
    experiment_family: str = ""         # from ExperimentFamily
    project: str = ""

    # Lifecycle
    state: str = ""                     # from TrialState
    started_at: str = ""                # ISO 8601 UTC
    completed_at: str | None = None

    # Context membership
    context_ids: list[str] = field(default_factory=list)  # which Contexts this belongs to

    # Lineage (explicit, not inferred)
    inputs: list[Event] = field(default_factory=list)
    outputs: list[Event] = field(default_factory=list)

    # Compute
    backend: str = ""                   # vast, modal, spartan, runpod
    gpu_type: str = ""
    num_gpus: int = 0
    wall_time_hours: float = 0.0
    cost_usd: float = 0.0

    # Provenance
    git_commit: str = ""

    # Extension metadata (method-specific, backend-specific)
    metadata: dict[str, Any] = field(default_factory=dict)


# ============================================================
# StudyDefinition — HPO study / experiment campaign
# ============================================================

@dataclass
class StudyDefinition:
    """Configuration for an HPO study or experiment campaign.

    Defines what to optimize, how to search, and budget constraints.
    The orchestrator (hpo_master) reads this to drive trial creation.
    """
    _schema: str = "StudyDefinition"
    _schema_version: str = "1"

    study_name: str = ""
    experiment_family: str = ""         # from ExperimentFamily
    project: str = ""

    # Objective
    objective_name: str = ""            # e.g. "holdout_kl", "mean_reward", "aggregate_score"
    objective_direction: str = "minimize"  # minimize | maximize

    # Search space (method-specific parameter ranges)
    search_space: dict[str, Any] = field(default_factory=dict)

    # Budget
    max_trials: int = 0
    max_total_cost_usd: float = 0.0
    max_trial_hours: float = 0.0

    # Backend preference
    preferred_backend: str = ""         # vast | modal | spartan
    gpu_config: str = ""                # e.g. "1xPRO6000S"

    # HPO engine
    engine: str = ""                    # vizier_gp_bandit | optuna_tpe | grid | manual

    # Model references (method-specific)
    base_models: dict[str, str] = field(default_factory=dict)
    # e.g. {"teacher": "Qwen/Qwen3.5-4B-Base", "student": "Qwen/Qwen3.5-0.8B-Base"}

    created_at: str = ""


# ============================================================
# TrialConfig — input contract for a trial
# ============================================================

@dataclass
class TrialConfig:
    """Configuration for a single trial (input to an Execution).

    Base fields are shared across all methods and backends.
    Method-specific params go in the `params` dict.
    HPO context is optional (None for manual/diagnostic trials).
    """
    _schema: str = TRIAL_CONTRACT_SCHEMA
    _schema_version: str = TRIAL_CONTRACT_VERSION

    # Identity
    trial_id: str = ""                  # globally unique
    study_name: str = ""                # parent study
    trial_number: int = 0               # sequential within study
    experiment_family: str = ""         # from ExperimentFamily
    project: str = ""                   # sn97, sn120, ...

    # Execution target
    backend: str = ""                   # vast | modal | spartan | runpod
    gpu_config: str = ""                # e.g. "4xH100_80GB", "1xPRO6000S"
    max_hours: float = 0.0              # budget cap (hours)
    max_cost_usd: float = 0.0          # budget cap ($)

    # Method-specific params (opaque to platform)
    params: dict[str, Any] = field(default_factory=dict)

    # HPO context (optional — None for manual/diagnostic trials)
    hpo_engine: str | None = None       # vizier | optuna | manual
    search_space_id: str | None = None

    # Provenance
    git_commit: str = ""
    created_at: str = ""                # ISO 8601 UTC


# ============================================================
# TrialResult — output contract for a trial
# ============================================================

@dataclass
class TrialResult:
    """Result of a single trial (output of an Execution).

    Base fields are shared across all methods.
    Method-specific metrics go in the `metrics` dict.
    """
    _schema: str = TRIAL_CONTRACT_SCHEMA
    _schema_version: str = TRIAL_CONTRACT_VERSION

    # Identity
    trial_id: str = ""
    trial_state: str = ""               # from TrialState

    # Objective (primary metric for HPO)
    objective: float = float("inf")
    objective_direction: str = "minimize"  # minimize | maximize

    # Timing
    wall_time_hours: float = 0.0
    compute_time_gpu_hours: float = 0.0

    # Cost
    cost_usd: float = 0.0
    cost_per_step: float | None = None

    # Metrics (method-specific, flat dict for W&B compatibility)
    metrics: dict[str, Any] = field(default_factory=dict)

    # Artifacts produced (by ID)
    artifact_ids: list[str] = field(default_factory=list)

    # Failure info (if any)
    failure: FailureRecord | None = None

    # Tracking references
    wandb_run_id: str | None = None
    wandb_url: str | None = None

    # Backend info
    backend: str = ""
    instance_id: str | None = None
    gpu_type: str = ""
    num_gpus: int = 0

    # Completed timestamp
    completed_at: str = ""              # ISO 8601 UTC


# ============================================================
# FailureRecord — structured failure info
# ============================================================

@dataclass
class FailureRecord:
    """Structured failure information for a trial.

    See failure/taxonomy.py for the full failure type hierarchy.
    """
    _schema: str = "FailureRecord"
    _schema_version: str = "1"

    failure_type: str = ""              # from FailureType enum
    message: str = ""
    timestamp: str = ""                 # ISO 8601 UTC
    retryable: bool = False
    retry_count: int = 0
    max_retries: int = 0

    # Context
    phase: str = ""                     # setup | training | eval | upload | teardown
    step: int | None = None             # training step at failure (if applicable)
    exit_code: int | None = None
    log_tail: list[str] = field(default_factory=list)  # last N lines of output
