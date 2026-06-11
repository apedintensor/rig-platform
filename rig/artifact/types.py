"""
Typed artifact registry — first-class artifacts with stable identity.

Design influence: Vertex AI treats artifacts as typed nodes in a metadata
graph with schema, producer/consumer relationships, and separate promotion
via Model Registry. We adopt typed artifacts with explicit lineage but keep
the registry lightweight (JSON files, not a database service).

Every artifact has:
  - Stable identity (survives moves, renames, backend changes)
  - Type (from ArtifactType enum)
  - Schema + version
  - URI (where data lives)
  - Producer execution (which Execution created it)
  - Consumer executions (which Executions used it — append-only)
  - Promotion state (raw → candidate → benchmarked → deployable → deployed)

See: docs/re-architecture-spec.md §10 (strengthened)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ============================================================
# Enums
# ============================================================

class ArtifactType(str, Enum):
    """Registry of all artifact types in the platform."""
    DATASET = "dataset"
    CHECKPOINT = "checkpoint"
    ADAPTER = "adapter"               # LoRA/QLoRA adapter
    MODEL = "model"                   # full merged model
    EVAL_RESULT = "eval_result"
    BENCHMARK = "benchmark"
    ROLLOUT = "rollout"
    TEACHER_CACHE = "teacher_cache"   # teacher logits cache
    REWARD_CACHE = "reward_cache"     # reward model score cache
    PIPELINE_MANIFEST = "pipeline_manifest"


class PromotionState(str, Enum):
    """Artifact lifecycle states.

    State machine:
      raw → candidate → benchmarked → deployable → deployed
      any → archived
    """
    RAW = "raw"                       # just produced by a trial
    CANDIDATE = "candidate"           # trial objective improved over study best
    BENCHMARKED = "benchmarked"       # full benchmark eval completed
    DEPLOYABLE = "deployable"         # deploy gate passed
    DEPLOYED = "deployed"             # live in production
    ARCHIVED = "archived"             # superseded, kept for reference


# ============================================================
# Retention policy
# ============================================================

class RetentionPolicy(str, Enum):
    """How long to keep an artifact."""
    PERMANENT = "permanent"           # never auto-delete
    UNTIL_SUPERSEDED = "until_superseded"  # delete when better artifact promoted
    TRIAL_SCOPED = "trial_scoped"     # delete N days after study concludes
    EPHEMERAL = "ephemeral"           # destroyed with compute instance


# ============================================================
# Per-type metadata schemas
# ============================================================

# These define what metadata fields are expected per artifact type.
# All fields are optional (schema versioning rule from §7A.3).

ARTIFACT_METADATA_SCHEMAS: dict[str, dict] = {
    "dataset": {
        "_schema": "DatasetArtifact",
        "_schema_version": "1",
        "fields": {
            "name": "str",
            "format": "str",           # parquet, arrow, jsonl, hf_streaming
            "num_samples": "int",
            "columns": "list[str]",
            "split": "str",            # train, eval, test
            "source": "str",           # hf, local, generated
            "avg_seq_len": "float",
        },
        "retention": RetentionPolicy.PERMANENT,
        "deletable": False,            # only if deprecated AND no consumers
    },
    "checkpoint": {
        "_schema": "CheckpointArtifact",
        "_schema_version": "1",
        "fields": {
            "model_arch": "str",
            "param_count": "int",
            "step": "int",
            "format": "str",           # safetensors, pytorch, hf
            "resume_compatible": "bool",
        },
        "retention": RetentionPolicy.TRIAL_SCOPED,
        "retention_days": 30,
        "deletable": True,             # after retention period, unless promoted
    },
    "adapter": {
        "_schema": "AdapterArtifact",
        "_schema_version": "1",
        "fields": {
            "base_model": "str",
            "lora_r": "int",
            "lora_alpha": "int",
            "target_modules": "list[str]",
            "merged": "bool",
        },
        "retention": RetentionPolicy.TRIAL_SCOPED,
        "retention_days": 30,
        "deletable": True,
    },
    "model": {
        "_schema": "ModelArtifact",
        "_schema_version": "1",
        "fields": {
            "model_arch": "str",
            "param_count": "int",
            "format": "str",
            "tokenizer_vocab_size": "int",
            "origin": "str",           # trained, merged, downloaded
        },
        "retention": RetentionPolicy.PERMANENT,
        "deletable": False,            # only if archived AND no consumers
    },
    "eval_result": {
        "_schema": "EvalResultArtifact",
        "_schema_version": "1",
        "fields": {
            "eval_method": "str",      # vllm, hf, task_runner
            "eval_dataset": "str",
            "scores": "dict",
            "per_sample_results_uri": "str",
            "comparison_models": "list[str]",
        },
        "retention": RetentionPolicy.PERMANENT,
        "deletable": False,            # small, always keep
    },
    "benchmark": {
        "_schema": "BenchmarkArtifact",
        "_schema_version": "1",
        "fields": {
            "benchmark_version": "str",
            "num_prompts": "int",
            "models_compared": "list[str]",
            "ranking": "dict",
        },
        "retention": RetentionPolicy.PERMANENT,
        "deletable": False,
    },
    "rollout": {
        "_schema": "RolloutArtifact",
        "_schema_version": "1",
        "fields": {
            "policy_model": "str",
            "num_rollouts": "int",
            "temperature": "float",
            "reward_stats": "dict",
            "filtered": "bool",
        },
        "retention": RetentionPolicy.TRIAL_SCOPED,
        "retention_days": 30,
        "deletable": True,
    },
    "teacher_cache": {
        "_schema": "TeacherCacheArtifact",
        "_schema_version": "1",
        "fields": {
            "teacher_model": "str",
            "dataset_hash": "str",
            "generation_params": "dict",
        },
        "retention": RetentionPolicy.UNTIL_SUPERSEDED,
        "deletable": False,            # expensive to regenerate — require human approval
    },
    "reward_cache": {
        "_schema": "RewardCacheArtifact",
        "_schema_version": "1",
        "fields": {
            "reward_model": "str",
            "rollout_hash": "str",
            "threshold": "float",
        },
        "retention": RetentionPolicy.TRIAL_SCOPED,
        "retention_days": 60,
        "deletable": True,
    },
    "pipeline_manifest": {
        "_schema": "PipelineManifestArtifact",
        "_schema_version": "1",
        "fields": {
            "pipeline_type": "str",
            "steps": "list[dict]",
            "status": "str",
        },
        "retention": RetentionPolicy.PERMANENT,
        "deletable": False,
    },
}


# ============================================================
# Core Artifact dataclass
# ============================================================

@dataclass
class Artifact:
    """A versioned, typed data object with stable identity and lineage.

    Every checkpoint, dataset, eval result, rollout, etc. is an Artifact.
    Artifacts are the nodes in the lineage graph; Events are the edges.
    """
    # Identity (immutable after creation)
    artifact_id: str = ""               # globally unique: "{project}/{type}/{name}@{version}"
    artifact_type: str = ""             # from ArtifactType enum
    _schema: str = "Artifact"           # base schema; per-type schema in metadata
    _schema_version: str = "1"

    # Location
    uri: str = ""                       # "r2://rig-artifacts/...", "local://runs/..."
    size_bytes: int = 0
    checksum: str | None = None         # sha256

    # Type-specific metadata (fields defined by per-type schema)
    metadata: dict[str, Any] = field(default_factory=dict)

    # Lineage
    producer_execution_id: str = ""     # which Execution created this
    consumer_execution_ids: list[str] = field(default_factory=list)  # append-only

    # Lifecycle
    promotion_state: str = "raw"        # from PromotionState
    created_at: str = ""                # ISO 8601 UTC
    expires_at: str | None = None       # auto-cleanup timestamp (None = no expiry)

    # Provenance
    project: str = ""                   # sn97, sn120
    git_commit: str | None = None
