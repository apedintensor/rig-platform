"""Backend layer — pluggable compute dispatch."""

from rig.backend.protocol import (
    Backend,
    CostEstimate,
    InstanceHandle,
    InstanceOffer,
    InstanceState,
    InstanceStatus,
    ResourceSpec,
)
from rig.backend.registry import get_backend, list_backends, register

__all__ = [
    "Backend",
    "CostEstimate",
    "InstanceHandle",
    "InstanceOffer",
    "InstanceState",
    "InstanceStatus",
    "ResourceSpec",
    "get_backend",
    "list_backends",
    "register",
]
