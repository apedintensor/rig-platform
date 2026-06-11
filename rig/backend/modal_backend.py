"""
Modal backend — serverless function dispatch.

Modal is fundamentally different from SSH-based backends:
  - No instances to manage (serverless)
  - Training code runs as a Modal function
  - Results return directly from the function call
  - Cost is per-second, no idle time
  - No SSH, no file transfer

The Backend protocol accommodates this by:
  - search_instances() returns a single synthetic "serverless" offer
  - launch() invokes the Modal function (blocks until completion)
  - poll() returns COMPLETED immediately (synchronous execution)
  - collect_files() returns the function result dict
  - destroy() is a no-op

Phase C: runtime implementation.
Requires: modal SDK installed.
"""

from __future__ import annotations

import time
from typing import Any

from rig.backend.protocol import (
    Backend,
    CostEstimate,
    InstanceHandle,
    InstanceOffer,
    InstanceState,
    InstanceStatus,
    ResourceSpec,
)


class ModalBackend:
    """Modal serverless backend implementing the rig Backend protocol.

    Usage requires task repo to define a Modal app with training functions.
    The ModalBackend wraps the function call in the Backend protocol.
    """

    def __init__(self, modal_app: Any = None, train_fn: Any = None):
        """Initialize with a Modal app and training function.

        Args:
            modal_app: modal.App instance (from task repo's modal_train.py)
            train_fn: The Modal remote function to call for training
        """
        self._app = modal_app
        self._train_fn = train_fn
        self._last_result: dict[str, Any] = {}

    @property
    def name(self) -> str:
        return "modal"

    def search_instances(self, spec: ResourceSpec) -> list[InstanceOffer]:
        """Return a single synthetic 'serverless' offer.

        Modal doesn't have instances — it's serverless.
        We return a dummy offer so the Backend protocol flow works.
        """
        return [InstanceOffer(
            offer_id="modal-serverless",
            backend="modal",
            gpu_type=spec.gpu_type or "A10G",
            num_gpus=spec.num_gpus,
            vram_gb=24.0,  # typical Modal GPU
            disk_gb=100.0,
            dph=0.0,  # per-second billing, can't estimate as $/hr easily
            region="us",
            metadata={"serverless": True},
        )]

    def launch(
        self,
        offer: InstanceOffer,
        spec: "LaunchSpec",
    ) -> InstanceHandle:
        """Invoke the Modal function. Blocks until completion.

        For Modal, launch() is synchronous — the function runs to completion
        and the result is stored for collect_files() to retrieve.

        spec.command is passed for reference. spec.data_files and spec.bootstrap
        are not used (Modal handles data via volumes, deps via image).
        """
        from rig.backend.protocol import LaunchSpec
        command = spec.command
        env = spec.env
        if self._app is None or self._train_fn is None:
            raise RuntimeError(
                "ModalBackend requires modal_app and train_fn. "
                "Initialize with ModalBackend(modal_app=app, train_fn=fn)"
            )

        t_start = time.time()
        call_id = f"modal-{int(t_start)}"

        try:
            # Parse env vars that should become function kwargs
            kwargs = dict(env)  # pass env as kwargs
            kwargs["command"] = command  # pass command for reference

            with self._app.run():
                raw_result = self._train_fn.remote(**kwargs)

            self._last_result = raw_result if isinstance(raw_result, dict) else {"result": raw_result}
            self._last_result["_wall_time_sec"] = time.time() - t_start

        except Exception as e:
            self._last_result = {
                "error": str(e),
                "_wall_time_sec": time.time() - t_start,
            }

        return InstanceHandle(
            backend="modal",
            instance_id=call_id,
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            resource_spec=ResourceSpec(gpu_type=offer.gpu_type, num_gpus=offer.num_gpus),
            offer=offer,
            metadata={"result": self._last_result},
        )

    def poll(self, handle: InstanceHandle) -> InstanceStatus:
        """Modal executions are synchronous — always returns COMPLETED."""
        result = handle.metadata.get("result", {})
        wall_sec = result.get("_wall_time_sec", 0)

        if "error" in result:
            return InstanceStatus(
                state=InstanceState.FAILED,
                exit_code=1,
                elapsed_hours=wall_sec / 3600,
                log_tail=[result["error"]],
            )

        return InstanceStatus(
            state=InstanceState.COMPLETED,
            exit_code=0,
            elapsed_hours=wall_sec / 3600,
        )

    def collect_files(
        self,
        handle: InstanceHandle,
        paths: list[str],
    ) -> dict[str, bytes]:
        """Return the stored function result as serialized JSON.

        Modal functions return Python dicts directly — no file transfer.
        We serialize the result dict and return it under a 'result.json' key.
        """
        import json
        result = handle.metadata.get("result", {})
        return {"result.json": json.dumps(result).encode()}

    def destroy(self, handle: InstanceHandle) -> None:
        """No-op for Modal — nothing to clean up."""
        pass

    def estimate_cost(
        self,
        spec: ResourceSpec,
        duration_hours: float,
    ) -> CostEstimate:
        """Rough cost estimate for Modal (per-second billing)."""
        # Modal A10G: ~$0.000463/sec ≈ $1.67/hr
        # Modal A100: ~$0.001233/sec ≈ $4.44/hr
        gpu_rates = {
            "A10G": 1.67,
            "T4": 0.59,
            "A100": 4.44,
            "H100": 8.25,
        }
        rate = gpu_rates.get(spec.gpu_type, 2.0) * spec.num_gpus
        return CostEstimate(
            expected_usd=rate * duration_hours,
            dph=rate,
            estimated_hours=duration_hours,
            notes=f"Modal per-second billing, ~${rate:.2f}/hr",
        )
