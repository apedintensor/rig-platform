"""
Backend protocol — the interface every compute backend must implement.

A Backend abstracts instance lifecycle across providers:
  Vast.ai:   SSH-based. Create → SCP upload → SSH run → SCP collect → destroy.
  Modal:     Serverless. Direct Python call → return value.
  Spartan:   SLURM. sbatch submit → squeue poll → filesystem collect.
  RunPod:    Pod + volume. Create pod → volume mount → run → collect → destroy.

The platform calls Backend methods; it never SSHs, creates instances,
or manages infrastructure directly. Training scripts are opaque commands
that the backend executes.

See: docs/re-architecture-spec.md §14
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol, runtime_checkable


# ============================================================
# Data types for backend communication
# ============================================================

@dataclass
class ResourceSpec:
    """What compute resources a trial needs."""
    gpu_type: str = ""                  # e.g. "H100_80GB", "PRO_6000_S", "A100_80GB"
    num_gpus: int = 1
    disk_gb: float = 100.0
    min_vram_gb: float = 0.0            # minimum per-GPU VRAM
    max_dph: float = 0.0                # maximum $/hr (0 = no limit)
    max_hours: float = 0.0              # maximum runtime (0 = no limit)
    docker_image: str | None = None     # Docker image requirement (Vast, RunPod)
    cuda_version: str | None = None     # minimum CUDA version


@dataclass
class InstanceOffer:
    """A concrete instance available for use.

    For Vast.ai: a search result from `vastai search offers`.
    For Modal: a synthetic "serverless" offer (always available).
    For Spartan: a partition + QOS combination.
    """
    offer_id: str = ""                  # provider-specific ID
    backend: str = ""                   # vast | modal | spartan | runpod
    gpu_type: str = ""
    num_gpus: int = 1
    vram_gb: float = 0.0
    disk_gb: float = 0.0
    dph: float = 0.0                    # $/hr (0 for Spartan)
    region: str = ""
    reliability_score: float | None = None  # 0-1, from backend history
    metadata: dict[str, Any] = field(default_factory=dict)


class InstanceState(str, Enum):
    """Instance lifecycle states."""
    PENDING = "PENDING"           # created, not yet running
    SETTING_UP = "SETTING_UP"     # installing deps, uploading files
    RUNNING = "RUNNING"           # executing the command
    COMPLETED = "COMPLETED"       # command finished successfully
    FAILED = "FAILED"             # command or instance failed
    DESTROYED = "DESTROYED"       # instance torn down


@dataclass
class InstanceStatus:
    """Current state of a running instance."""
    state: InstanceState = InstanceState.PENDING
    exit_code: int | None = None
    elapsed_hours: float = 0.0
    cost_so_far_usd: float = 0.0
    log_tail: list[str] = field(default_factory=list)  # last N lines of output
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class InstanceHandle:
    """Opaque handle to a launched instance.

    Returned by Backend.launch(), passed to poll/collect/destroy.
    """
    backend: str = ""
    instance_id: str = ""               # provider-specific (Vast instance ID, Modal call ID, SLURM job ID)
    created_at: str = ""                # ISO 8601 UTC
    resource_spec: ResourceSpec = field(default_factory=ResourceSpec)
    offer: InstanceOffer = field(default_factory=InstanceOffer)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class LaunchSpec:
    """Everything the backend needs to launch a trial.

    Bundles command, environment, files, data staging, and bootstrap mode
    into a single structured argument for Backend.launch().
    """
    command: str                                                    # shell command to execute (e.g. "torchrun ... train.py ...")
    env: dict[str, str] = field(default_factory=dict)               # environment variables; may be empty — backends must handle gracefully
    files: dict[str, bytes] = field(default_factory=dict)           # small launch artifacts: {remote_path: content}
    data_files: dict[str, str] = field(default_factory=dict)        # bulk data staging: {remote_path: local_path}
    bootstrap: str = "none"                                         # "none" = raw command; "training" = on-instance setup (deps, env verify) before command


@dataclass
class CostEstimate:
    """Estimated cost for a trial on a backend."""
    min_usd: float = 0.0
    max_usd: float = 0.0
    expected_usd: float = 0.0
    dph: float = 0.0
    estimated_hours: float = 0.0
    notes: str = ""


# ============================================================
# Backend protocol
# ============================================================

@runtime_checkable
class Backend(Protocol):
    """Interface every compute backend must implement.

    Implementations: vast.py, modal.py, spartan.py, runpod.py (dormant).
    The platform calls these methods; it never manages infrastructure directly.
    """

    @property
    def name(self) -> str:
        """Backend identifier: 'vast', 'modal', 'spartan', 'runpod'."""
        ...

    def search_instances(self, spec: ResourceSpec) -> list[InstanceOffer]:
        """Find available instances matching resource requirements.

        For serverless backends (Modal): returns a single synthetic offer.
        For HPC (Spartan): returns partition/QOS options.
        """
        ...

    def launch(
        self,
        offer: InstanceOffer,
        spec: LaunchSpec,
    ) -> InstanceHandle:
        """Launch a trial on the selected instance.

        Args:
            offer: Instance to use (from search_instances).
            spec: LaunchSpec with command, env, files, data staging, and bootstrap mode.

        Returns:
            Handle for subsequent poll/collect/destroy calls.
        """
        ...

    def poll(self, handle: InstanceHandle) -> InstanceStatus:
        """Check current status of a launched instance.

        Should be safe to call frequently (every 30-60s).
        """
        ...

    def collect_files(
        self,
        handle: InstanceHandle,
        paths: list[str],
    ) -> dict[str, bytes]:
        """Download files from the instance.

        Args:
            paths: Remote paths to download.

        Returns:
            Dict of path → content. Missing files are omitted (not errors).
        """
        ...

    def destroy(self, handle: InstanceHandle) -> None:
        """Tear down the instance. Idempotent — safe to call multiple times."""
        ...

    def estimate_cost(
        self,
        spec: ResourceSpec,
        duration_hours: float,
    ) -> CostEstimate:
        """Estimate cost for a trial with given resources and duration."""
        ...
