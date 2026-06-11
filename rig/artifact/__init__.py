"""Artifact type registry, lifecycle, and promotion."""

from rig.artifact.types import (
    Artifact,
    ArtifactType,
    PromotionState,
)
from rig.artifact.lifecycle import PROMOTION_RULES

__all__ = [
    "Artifact",
    "ArtifactType",
    "PromotionState",
    "PROMOTION_RULES",
]
