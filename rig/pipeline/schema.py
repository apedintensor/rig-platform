"""
Pipeline manifest — lightweight tracked multi-step workflows.

A pipeline is a sequence of Executions that together accomplish a goal
(e.g., train → eval → benchmark → deploy gate). Pipeline manifests are
PipelineManifestArtifacts — they record what steps ran, what they produced,
and whether the pipeline succeeded.

Pipelines are NOT DAGs with a scheduler. The agent skill or human executes
steps in sequence. The manifest is a tracking record, not an orchestration
engine.

See: docs/re-architecture-spec.md §12A
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class PipelineStatus(str, Enum):
    """Pipeline lifecycle states."""
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass
class PipelineStep:
    """A single step in a pipeline.

    Each step references an Execution and its input/output artifacts.
    """
    step_name: str = ""                 # human-readable: "train", "eval", "benchmark", "deploy_gate"
    execution_id: str = ""              # the Execution that ran this step
    status: str = ""                    # from PipelineStatus
    started_at: str = ""                # ISO 8601 UTC
    completed_at: str | None = None

    # Artifact references (by artifact_id)
    input_artifact_ids: list[str] = field(default_factory=list)
    output_artifact_ids: list[str] = field(default_factory=list)

    # Step-specific result (optional)
    result: dict[str, Any] = field(default_factory=dict)
    # e.g. {"decision": "hold", "reason": "KL 0.1111 > king 0.0775"}


@dataclass
class PipelineManifest:
    """A tracked multi-step workflow.

    Stored as a PipelineManifestArtifact in R2 / local runs/.
    """
    _schema: str = "PipelineManifest"
    _schema_version: str = "1"

    # Identity
    pipeline_id: str = ""               # globally unique
    pipeline_type: str = ""             # e.g. "distillation_e2e", "sft_deploy", "hpo_study"
    project: str = ""                   # sn97, sn120

    # Lifecycle
    status: str = ""                    # from PipelineStatus
    started_at: str = ""
    completed_at: str | None = None

    # Steps (ordered)
    steps: list[PipelineStep] = field(default_factory=list)

    # Context
    study_name: str | None = None       # parent study (if HPO pipeline)
    context_ids: list[str] = field(default_factory=list)

    # Provenance
    git_commit: str = ""
    triggered_by: str = ""              # "agent", "human", "hpo_master"
