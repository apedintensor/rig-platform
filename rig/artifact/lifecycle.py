"""
Artifact promotion state machine and lifecycle rules.

See: docs/re-architecture-spec.md §10.4, §11.4
"""

from __future__ import annotations

from dataclasses import dataclass
from rig.artifact.types import PromotionState


@dataclass
class PromotionRule:
    """A rule governing state transitions in the promotion pipeline."""
    from_state: PromotionState
    to_state: PromotionState
    trigger: str                        # what causes the transition
    automated: bool                     # fully automated or needs human/agent
    description: str


# The promotion state machine
PROMOTION_RULES: list[PromotionRule] = [
    PromotionRule(
        from_state=PromotionState.RAW,
        to_state=PromotionState.CANDIDATE,
        trigger="trial_completes_with_valid_objective_and_improves_study_best",
        automated=True,
        description="Auto-promoted when trial objective beats study's previous best.",
    ),
    PromotionRule(
        from_state=PromotionState.CANDIDATE,
        to_state=PromotionState.BENCHMARKED,
        trigger="full_benchmark_eval_completes",
        automated=False,
        description="Agent triggers benchmark eval; result auto-recorded on completion.",
    ),
    PromotionRule(
        from_state=PromotionState.BENCHMARKED,
        to_state=PromotionState.DEPLOYABLE,
        trigger="deploy_gate_passes",
        automated=False,
        description="Deploy gate checks (beats king, no regressions). Agent triggers gate.",
    ),
    PromotionRule(
        from_state=PromotionState.DEPLOYABLE,
        to_state=PromotionState.DEPLOYED,
        trigger="human_approval_and_deployment_success",
        automated=False,
        description="Human approves deployment. Irreversible for some targets (Chutes one-hotkey-one-commit).",
    ),
    PromotionRule(
        from_state=PromotionState.RAW,
        to_state=PromotionState.ARCHIVED,
        trigger="superseded_or_retention_expired",
        automated=True,
        description="Auto-archived after retention period if not promoted.",
    ),
    PromotionRule(
        from_state=PromotionState.CANDIDATE,
        to_state=PromotionState.ARCHIVED,
        trigger="superseded_by_better_candidate",
        automated=True,
        description="Auto-archived when a better candidate is promoted.",
    ),
    PromotionRule(
        from_state=PromotionState.BENCHMARKED,
        to_state=PromotionState.ARCHIVED,
        trigger="superseded_by_better_benchmarked",
        automated=False,
        description="Archived with human review when better model is benchmarked.",
    ),
    PromotionRule(
        from_state=PromotionState.DEPLOYED,
        to_state=PromotionState.ARCHIVED,
        trigger="manual_sunset",
        automated=False,
        description="Manual archive of deployed model (e.g., sunset old version).",
    ),
]


def valid_transitions(from_state: PromotionState) -> list[PromotionState]:
    """Return valid next states from a given promotion state."""
    return [r.to_state for r in PROMOTION_RULES if r.from_state == from_state]
