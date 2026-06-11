"""
Phase C tests — backend implementations (no real GPUs needed).

Tests backend protocol compliance, registry, and logic without
making real API calls or SSH connections. Uses mocking where needed.
"""

import json
import pytest

from rig.backend.protocol import (
    Backend,
    CostEstimate,
    InstanceHandle,
    InstanceOffer,
    InstanceState,
    InstanceStatus,
    ResourceSpec,
)


# ============================================================
# Backend registry
# ============================================================

class TestRegistry:
    def test_list_backends_includes_vast(self):
        from rig.backend.registry import list_backends
        backends = list_backends()
        assert "vast" in backends

    def test_list_backends_includes_modal(self):
        from rig.backend.registry import list_backends
        backends = list_backends()
        assert "modal" in backends

    def test_list_backends_includes_spartan(self):
        from rig.backend.registry import list_backends
        backends = list_backends()
        assert "spartan" in backends

    def test_get_backend_vast(self):
        from rig.backend.registry import get_backend
        backend = get_backend("vast")
        assert backend.name == "vast"

    def test_get_backend_modal(self):
        from rig.backend.registry import get_backend
        # Modal requires app and train_fn, but should instantiate with defaults
        backend = get_backend("modal")
        assert backend.name == "modal"

    def test_get_backend_spartan(self):
        from rig.backend.registry import get_backend
        backend = get_backend("spartan")
        assert backend.name == "spartan"

    def test_get_backend_unknown_raises(self):
        from rig.backend.registry import get_backend
        with pytest.raises(ValueError, match="Unknown backend"):
            get_backend("nonexistent")

    def test_custom_backend_registration(self):
        from rig.backend.registry import register, get_backend, _REGISTRY

        class DummyBackend:
            @property
            def name(self):
                return "dummy"

        register("dummy", DummyBackend)
        try:
            backend = get_backend("dummy")
            assert backend.name == "dummy"
        finally:
            del _REGISTRY["dummy"]


# ============================================================
# Vast.ai backend
# ============================================================

class TestVastBackend:
    def test_name(self):
        from rig.backend.vast import VastBackend
        b = VastBackend()
        assert b.name == "vast"

    def test_gpu_config_parsing(self):
        from rig.backend.vast import _parse_gpu_config
        name, count = _parse_gpu_config("4xH100_80GB")
        assert count == 4
        assert "H100" in name

    def test_gpu_config_known_shorthand(self):
        from rig.backend.vast import _parse_gpu_config
        name, count = _parse_gpu_config("1xPRO6000S")
        assert count == 1
        assert "PRO 6000" in name

    def test_estimate_cost_no_offers(self):
        """estimate_cost should handle no offers gracefully."""
        from rig.backend.vast import VastBackend
        b = VastBackend()
        # This will fail to search (no vastai CLI) but should not crash
        estimate = b.estimate_cost(
            ResourceSpec(gpu_type="NONEXISTENT_GPU"),
            duration_hours=1.0,
        )
        assert isinstance(estimate, CostEstimate)


# ============================================================
# Modal backend
# ============================================================

class TestModalBackend:
    def test_name(self):
        from rig.backend.modal_backend import ModalBackend
        b = ModalBackend()
        assert b.name == "modal"

    def test_search_returns_serverless_offer(self):
        from rig.backend.modal_backend import ModalBackend
        b = ModalBackend()
        offers = b.search_instances(ResourceSpec(gpu_type="A10G", num_gpus=1))
        assert len(offers) == 1
        assert offers[0].backend == "modal"
        assert offers[0].metadata.get("serverless") is True

    def test_destroy_is_noop(self):
        from rig.backend.modal_backend import ModalBackend
        b = ModalBackend()
        handle = InstanceHandle(backend="modal", instance_id="test")
        b.destroy(handle)  # Should not raise

    def test_estimate_cost(self):
        from rig.backend.modal_backend import ModalBackend
        b = ModalBackend()
        est = b.estimate_cost(ResourceSpec(gpu_type="A100", num_gpus=1), duration_hours=2.0)
        assert est.expected_usd > 0
        assert "Modal" in est.notes

    def test_launch_without_app_raises(self):
        from rig.backend.modal_backend import ModalBackend
        from rig.backend.protocol import LaunchSpec
        b = ModalBackend()  # No app or train_fn
        offer = InstanceOffer(offer_id="test", backend="modal")
        with pytest.raises(RuntimeError, match="requires modal_app"):
            b.launch(offer, LaunchSpec(command="python train.py"))

    def test_collect_files_returns_json(self):
        from rig.backend.modal_backend import ModalBackend
        b = ModalBackend()
        handle = InstanceHandle(
            backend="modal",
            instance_id="test",
            metadata={"result": {"holdout_kl": 0.11}},
        )
        files = b.collect_files(handle, [])
        assert "result.json" in files
        data = json.loads(files["result.json"])
        assert data["holdout_kl"] == 0.11


# ============================================================
# Spartan backend
# ============================================================

class TestSpartanBackend:
    def test_name(self):
        from rig.backend.spartan import SpartanBackend
        b = SpartanBackend()
        assert b.name == "spartan"

    def test_search_instances_returns_partitions(self):
        from rig.backend.spartan import SpartanBackend
        b = SpartanBackend()
        offers = b.search_instances(ResourceSpec(gpu_type="A100_80GB", num_gpus=4))
        # Should find gpu-a100 and gpu-a100-short partitions
        assert len(offers) >= 1
        assert all(o.backend == "spartan" for o in offers)
        assert all(o.dph == 0.0 for o in offers)  # free

    def test_estimate_cost_is_zero(self):
        from rig.backend.spartan import SpartanBackend
        b = SpartanBackend()
        est = b.estimate_cost(ResourceSpec(num_gpus=4), duration_hours=10.0)
        assert est.expected_usd == 0.0
        assert "free" in est.notes.lower() or "University" in est.notes

    def test_destroy_does_not_crash(self):
        """destroy should not crash even without SSH access."""
        from rig.backend.spartan import SpartanBackend
        b = SpartanBackend(ssh_host="nonexistent.host")
        handle = InstanceHandle(backend="spartan", instance_id="12345")
        # SSH will fail but destroy should not raise
        b.destroy(handle)


# ============================================================
# Protocol compliance
# ============================================================

class TestProtocolCompliance:
    """Verify all backends satisfy the Backend protocol."""

    def test_vast_satisfies_protocol(self):
        from rig.backend.vast import VastBackend
        b = VastBackend()
        assert isinstance(b, Backend)

    def test_modal_satisfies_protocol(self):
        from rig.backend.modal_backend import ModalBackend
        b = ModalBackend()
        assert isinstance(b, Backend)

    def test_spartan_satisfies_protocol(self):
        from rig.backend.spartan import SpartanBackend
        b = SpartanBackend()
        assert isinstance(b, Backend)
