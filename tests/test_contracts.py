"""
Phase A contract tests — verify all types import and instantiate correctly.

These tests validate that the contract layer is self-consistent:
  - All dataclasses instantiate with defaults
  - All enums have expected members
  - All protocols are runtime-checkable
  - Schema versions are set
  - Cross-module references work
"""

import pytest


# ============================================================
# Trial schema
# ============================================================

def test_trial_config_defaults():
    from rig.trial.schema import TrialConfig
    tc = TrialConfig()
    assert tc._schema == "TrialContract"
    assert tc._schema_version == "1"
    assert tc.trial_id == ""
    assert tc.params == {}
    assert tc.hpo_engine is None


def test_trial_result_defaults():
    from rig.trial.schema import TrialResult
    tr = TrialResult()
    assert tr._schema == "TrialContract"
    assert tr.objective == float("inf")
    assert tr.objective_direction == "minimize"
    assert tr.artifact_ids == []
    assert tr.failure is None


def test_trial_state_enum():
    from rig.trial.schema import TrialState
    assert TrialState.COMPLETE == "COMPLETE"
    assert TrialState.INFRA_FAIL == "INFRA_FAIL"
    assert len(TrialState) == 8


def test_experiment_family_enum():
    from rig.trial.schema import ExperimentFamily
    assert ExperimentFamily.DISTILLATION == "DISTILLATION"
    assert ExperimentFamily.SFT == "SFT"
    assert ExperimentFamily.RL_GRPO == "RL_GRPO"
    assert len(ExperimentFamily) == 8


def test_context_defaults():
    from rig.trial.schema import Context
    c = Context(context_id="test", context_type="PROJECT", name="sn97")
    assert c._schema == "Context"
    assert c._schema_version == "1"
    assert c.execution_ids == []
    assert c.artifact_ids == []


def test_execution_defaults():
    from rig.trial.schema import Execution
    e = Execution(execution_id="train/test1", execution_type="TRAIN")
    assert e._schema == "Execution"
    assert e.inputs == []
    assert e.outputs == []
    assert e.metadata == {}


def test_event_defaults():
    from rig.trial.schema import Event
    ev = Event(execution_id="e1", artifact_id="a1", event_type="INPUT", role="training_data")
    assert ev.execution_id == "e1"
    assert ev.event_type == "INPUT"


def test_failure_record_defaults():
    from rig.trial.schema import FailureRecord
    fr = FailureRecord(failure_type="OOM", message="GPU out of memory")
    assert fr._schema == "FailureRecord"
    assert fr._schema_version == "1"
    assert fr.retryable is False
    assert fr.log_tail == []


def test_study_definition_defaults():
    from rig.trial.schema import StudyDefinition
    sd = StudyDefinition(study_name="proxy_sweep_v1", experiment_family="DISTILLATION")
    assert sd._schema == "StudyDefinition"
    assert sd._schema_version == "1"
    assert sd.objective_direction == "minimize"
    assert sd.search_space == {}
    assert sd.base_models == {}
    assert sd.max_trials == 0


def test_event_type_enum():
    from rig.trial.schema import EventType
    assert EventType.INPUT == "INPUT"
    assert EventType.OUTPUT == "OUTPUT"
    assert len(EventType) == 2


def test_execution_type_enum():
    from rig.trial.schema import ExecutionType
    assert ExecutionType.TRAIN == "TRAIN"
    assert ExecutionType.EVAL == "EVAL"
    assert ExecutionType.ROLLOUT == "ROLLOUT"
    assert len(ExecutionType) == 7


def test_objective_direction_enum():
    from rig.trial.schema import ObjectiveDirection
    assert ObjectiveDirection.MINIMIZE == "minimize"
    assert ObjectiveDirection.MAXIMIZE == "maximize"


# ============================================================
# Backend protocol
# ============================================================

def test_resource_spec_defaults():
    from rig.backend.protocol import ResourceSpec
    rs = ResourceSpec(gpu_type="H100_80GB", num_gpus=4)
    assert rs.disk_gb == 100.0
    assert rs.max_dph == 0.0


def test_instance_offer_defaults():
    from rig.backend.protocol import InstanceOffer
    io = InstanceOffer(offer_id="vast_12345", backend="vast")
    assert io.dph == 0.0
    assert io.metadata == {}


def test_instance_state_enum():
    from rig.backend.protocol import InstanceState
    assert InstanceState.RUNNING == "RUNNING"
    assert InstanceState.DESTROYED == "DESTROYED"


def test_backend_protocol_is_runtime_checkable():
    from rig.backend.protocol import Backend
    # Protocol itself is a type, not an instance
    assert hasattr(Backend, "__protocol_attrs__") or hasattr(Backend, "_is_protocol")


def test_cost_estimate_defaults():
    from rig.backend.protocol import CostEstimate
    ce = CostEstimate(expected_usd=2.50, dph=1.25, estimated_hours=2.0)
    assert ce.min_usd == 0.0


# ============================================================
# Artifact types
# ============================================================

def test_artifact_type_enum():
    from rig.artifact.types import ArtifactType
    assert ArtifactType.CHECKPOINT == "checkpoint"
    assert ArtifactType.DATASET == "dataset"
    assert ArtifactType.TEACHER_CACHE == "teacher_cache"
    assert len(ArtifactType) == 10


def test_promotion_state_enum():
    from rig.artifact.types import PromotionState
    assert PromotionState.RAW == "raw"
    assert PromotionState.DEPLOYED == "deployed"
    assert PromotionState.ARCHIVED == "archived"


def test_artifact_defaults():
    from rig.artifact.types import Artifact
    a = Artifact(artifact_id="sn97/checkpoint/test@v1", artifact_type="checkpoint")
    assert a._schema == "Artifact"
    assert a._schema_version == "1"
    assert a.promotion_state == "raw"
    assert a.consumer_execution_ids == []
    assert a.expires_at is None


def test_artifact_metadata_schemas_all_types_covered():
    from rig.artifact.types import ARTIFACT_METADATA_SCHEMAS, ArtifactType
    for at in ArtifactType:
        assert at.value in ARTIFACT_METADATA_SCHEMAS, f"Missing schema for {at.value}"


def test_retention_policy_enum():
    from rig.artifact.types import RetentionPolicy
    assert RetentionPolicy.PERMANENT == "permanent"
    assert RetentionPolicy.EPHEMERAL == "ephemeral"


# ============================================================
# Artifact lifecycle
# ============================================================

def test_promotion_rules_exist():
    from rig.artifact.lifecycle import PROMOTION_RULES
    assert len(PROMOTION_RULES) >= 7


def test_valid_transitions_from_raw():
    from rig.artifact.lifecycle import valid_transitions
    from rig.artifact.types import PromotionState
    transitions = valid_transitions(PromotionState.RAW)
    assert PromotionState.CANDIDATE in transitions
    assert PromotionState.ARCHIVED in transitions


def test_valid_transitions_from_candidate():
    from rig.artifact.lifecycle import valid_transitions
    from rig.artifact.types import PromotionState
    transitions = valid_transitions(PromotionState.CANDIDATE)
    assert PromotionState.BENCHMARKED in transitions
    assert PromotionState.ARCHIVED in transitions


def test_transitions_from_deployed():
    from rig.artifact.lifecycle import valid_transitions
    from rig.artifact.types import PromotionState
    transitions = valid_transitions(PromotionState.DEPLOYED)
    assert PromotionState.ARCHIVED in transitions  # manual sunset


# ============================================================
# Failure taxonomy
# ============================================================

def test_failure_type_enum():
    from rig.failure.taxonomy import FailureType
    assert FailureType.OOM == "OOM"
    assert FailureType.PREEMPTED == "PREEMPTED"
    assert FailureType.ROLLOUT_CRASH == "ROLLOUT_CRASH"


def test_failure_to_state_mapping():
    from rig.failure.taxonomy import FAILURE_TO_STATE, FailureType
    assert FAILURE_TO_STATE[FailureType.OOM] == "FAILED"
    assert FAILURE_TO_STATE[FailureType.INSTANCE_LAUNCH] == "INFRA_FAIL"
    assert FAILURE_TO_STATE[FailureType.EARLY_STOP] == "PARTIAL_SUCCESS"


def test_hpo_signal_rules():
    from rig.failure.taxonomy import is_hpo_signal, FailureType
    assert is_hpo_signal(FailureType.OOM) is True       # param-dependent
    assert is_hpo_signal(FailureType.NAN_LOSS) is True   # param-dependent
    assert is_hpo_signal(FailureType.PREEMPTED) is False  # noise
    assert is_hpo_signal(FailureType.INSTANCE_LAUNCH) is False  # noise


def test_retry_policy_lookup():
    from rig.failure.taxonomy import get_retry_policy, FailureType
    p = get_retry_policy(FailureType.OOM)
    assert p.retryable is False
    assert p.max_retries == 0

    p2 = get_retry_policy(FailureType.INSTANCE_LAUNCH)
    assert p2.retryable is True
    assert p2.max_retries == 3


def test_all_failure_types_have_state_mapping():
    from rig.failure.taxonomy import FAILURE_TO_STATE, FailureType
    for ft in FailureType:
        assert ft in FAILURE_TO_STATE, f"Missing state mapping for {ft.value}"


def test_all_failure_types_in_hpo_signal_sets():
    from rig.failure.taxonomy import HPO_SIGNAL_INCLUDED, HPO_SIGNAL_EXCLUDED, FailureType
    for ft in FailureType:
        assert ft in HPO_SIGNAL_INCLUDED or ft in HPO_SIGNAL_EXCLUDED, \
            f"{ft.value} not classified in HPO signal sets"


# ============================================================
# Tracking schema
# ============================================================

def test_wandb_base_config_structure():
    from rig.tracking.schema import WANDB_BASE_CONFIG
    assert "trial" in WANDB_BASE_CONFIG
    assert "method" in WANDB_BASE_CONFIG
    assert "backend" in WANDB_BASE_CONFIG
    assert "hpo" in WANDB_BASE_CONFIG
    assert "params" in WANDB_BASE_CONFIG
    assert "provenance" in WANDB_BASE_CONFIG


def test_wandb_base_summary_fields():
    from rig.tracking.schema import WANDB_BASE_SUMMARY
    assert "objective" in WANDB_BASE_SUMMARY
    assert "trial_state" in WANDB_BASE_SUMMARY
    assert "cost_usd" in WANDB_BASE_SUMMARY


# ============================================================
# Method adapter
# ============================================================

def test_method_adapter_is_runtime_checkable():
    from rig.methods.base import MethodAdapter
    assert hasattr(MethodAdapter, "__protocol_attrs__") or hasattr(MethodAdapter, "_is_protocol")


# ============================================================
# Pipeline schema
# ============================================================

def test_pipeline_manifest_defaults():
    from rig.pipeline.schema import PipelineManifest
    pm = PipelineManifest(pipeline_id="test/pipe1", pipeline_type="distillation_e2e")
    assert pm._schema == "PipelineManifest"
    assert pm._schema_version == "1"
    assert pm.steps == []
    assert pm.study_name is None


def test_pipeline_step_defaults():
    from rig.pipeline.schema import PipelineStep
    ps = PipelineStep(step_name="train", execution_id="train/h7")
    assert ps.input_artifact_ids == []
    assert ps.output_artifact_ids == []
    assert ps.result == {}


def test_pipeline_status_enum():
    from rig.pipeline.schema import PipelineStatus
    assert PipelineStatus.COMPLETED == "COMPLETED"
    assert PipelineStatus.CANCELLED == "CANCELLED"


# ============================================================
# Cross-module integration
# ============================================================

def test_trial_result_references_failure_record():
    """TrialResult.failure should accept a FailureRecord instance."""
    from rig.trial.schema import TrialResult, FailureRecord
    fr = FailureRecord(failure_type="OOM", message="GPU out of memory")
    tr = TrialResult(trial_id="test1", trial_state="FAILED", failure=fr)
    assert tr.failure.failure_type == "OOM"


def test_artifact_id_in_trial_result():
    """TrialResult should hold artifact IDs."""
    from rig.trial.schema import TrialResult
    tr = TrialResult(
        trial_id="test1",
        trial_state="COMPLETE",
        artifact_ids=["sn97/checkpoint/test@v1", "sn97/eval_result/test@v1"],
    )
    assert len(tr.artifact_ids) == 2


def test_execution_holds_events():
    """Execution should hold Event objects for lineage."""
    from rig.trial.schema import Execution, Event
    e = Execution(
        execution_id="train/test1",
        inputs=[Event(execution_id="train/test1", artifact_id="dataset/climbmix@v2",
                       event_type="INPUT", role="training_data")],
        outputs=[Event(execution_id="train/test1", artifact_id="sn97/checkpoint/test@v1",
                        event_type="OUTPUT", role="best_checkpoint")],
    )
    assert len(e.inputs) == 1
    assert len(e.outputs) == 1
    assert e.inputs[0].role == "training_data"


def test_full_package_import():
    """Verify the top-level rig package imports cleanly."""
    import rig
    assert rig.__version__ == "0.1.0"

    from rig.trial import (
        TrialConfig, TrialResult, TrialState, ExperimentFamily,
        Context, ContextType, Execution, ExecutionType,
        Event, EventType, FailureRecord, StudyDefinition,
        ObjectiveDirection,
    )
    from rig.backend import Backend, ResourceSpec, InstanceHandle, InstanceOffer, CostEstimate
    from rig.artifact import Artifact, ArtifactType, PromotionState, PROMOTION_RULES
    from rig.failure import FailureType, RetryPolicy, RETRY_POLICIES
    from rig.methods import MethodAdapter
    from rig.pipeline import PipelineManifest, PipelineStep, PipelineStatus
    from rig.tracking import WANDB_BASE_CONFIG, WANDB_BASE_SUMMARY
