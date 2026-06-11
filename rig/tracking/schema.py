"""
W&B schema specification — what goes into W&B config and summary.

W&B role boundaries (from spec §8A):
  W&B OWNS: time-series metrics, config comparison, run summary, system metrics.
  W&B DOES NOT OWN: artifact lineage, promotion state, canonical trial result,
    study-level state, artifact storage, cross-project registry, pipeline lineage.

Source of truth:
  Canonical result:   runs/{trial_id}/result.json (local) + R2 backup
  Promotion state:    rig-artifacts/{project}/registry.json
  Study state:        Optuna SQLite + runs/{study}/study.json
  Time-series:        W&B (visualization and comparison only)

See: docs/re-architecture-spec.md §8, §8A, §9
"""

from __future__ import annotations


# ============================================================
# W&B config namespace structure
# ============================================================

# Use nested namespaces to avoid flat-field bloat.
# W&B renders dot-notation: trial.id, method.family, backend.name

WANDB_BASE_CONFIG = {
    "trial": {
        "id": "str — globally unique trial ID",
        "number": "int — sequential within study",
        "study": "str — parent study name",
    },
    "method": {
        "family": "str — DISTILLATION | SFT | RL_GRPO | EVAL_ONLY | ...",
        # Method-specific fields added by method adapter:
        # Distillation: teacher, student, temperature, alpha, loss_type
        # SFT: base_model, lora_r, lora_alpha, packing
        # RL: policy_model, reward_model, kl_coeff, rollout_temperature
    },
    "backend": {
        "name": "str — vast | modal | spartan | runpod",
        "gpu_type": "str — e.g. H100_80GB",
        "num_gpus": "int",
        "gpu_config": "str — e.g. 4xH100_80GB",
        "instance_id": "str | None",
    },
    "hpo": {
        "engine": "str | None — vizier | optuna | manual",
        "search_space_id": "str | None",
    },
    "params": {
        # All hyperparameters: lr, scheduler, steps, warmup, etc.
        # Flat dict — contents are method-specific.
    },
    "provenance": {
        "git_commit": "str",
        "project": "str — sn97 | sn120",
        "schema_version": "str — TrialContract version",
    },
}


# ============================================================
# W&B summary fields (sortable, queryable)
# ============================================================

WANDB_BASE_SUMMARY = {
    "objective": "float — primary metric (HPO target)",
    "objective_direction": "str — minimize | maximize",
    "trial_state": "str — COMPLETE | FAILED | INFRA_FAIL | ...",
    "wall_time_hours": "float",
    "cost_usd": "float",
    "experiment_family": "str",
    # Method-specific summary fields added by method adapter:
    # Distillation: best_eval_kl, baseline_kl, delta_vs_king
    # SFT: final_val_loss
    # RL: mean_reward, kl_divergence
}


# ============================================================
# W&B time-series metric namespaces
# ============================================================

WANDB_METRIC_NAMESPACES = {
    "train/": "Training metrics — loss, lr, grad_norm, throughput",
    "eval/": "Evaluation metrics — holdout_kl, best_kl, task_scores",
    "system/": "System metrics — gpu_memory, gpu_utilization (auto-logged)",
    "cost/": "Cost tracking — cumulative_usd, dph",
}


# ============================================================
# Method extension schemas (what each method adds to W&B config)
# ============================================================

DISTILLATION_WANDB_EXTENSION = {
    "config": {
        "method.teacher": "str — teacher model HF ID",
        "method.student": "str — student model HF ID",
        "method.temperature": "float",
        "method.alpha": "float",
        "method.loss_type": "str — continuation_kl | tad | raw_kl",
    },
    "summary": {
        "best_eval_kl": "float | None",
        "baseline_kl": "float | None",
        "delta_vs_king": "float | None",
    },
}

SFT_WANDB_EXTENSION = {
    "config": {
        "method.base_model": "str",
        "method.lora_r": "int | None",
        "method.lora_alpha": "int | None",
        "method.packing": "bool",
        "method.data_mix": "dict — env → sample_count",
    },
    "summary": {
        "final_val_loss": "float | None",
    },
}

RL_GRPO_WANDB_EXTENSION = {
    "config": {
        "method.policy_model": "str",
        "method.reward_model": "str | None",
        "method.kl_coeff": "float",
        "method.rollout_temperature": "float",
        "method.num_rollouts": "int",
    },
    "summary": {
        "mean_reward": "float | None",
        "kl_divergence": "float | None",
    },
}

EVAL_WANDB_EXTENSION = {
    "config": {
        "method.model_path": "str",
        "method.eval_dataset": "str",
        "method.eval_method": "str — vllm | hf | task_runner",
    },
    "summary": {
        "aggregate_score": "float | None",
        "per_task_scores": "dict | None",
    },
}
