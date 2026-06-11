"""
Backend registry — discover and instantiate backend implementations.

Usage:
    from rig.backend.registry import get_backend, list_backends

    backend = get_backend("vast")
    offers = backend.search_instances(spec)

Backends auto-register when their module can be imported.
Missing dependencies (e.g., modal SDK) are handled gracefully.
"""

from __future__ import annotations

from typing import Any

from rig.backend.protocol import Backend


_REGISTRY: dict[str, type] = {}


def register(name: str, backend_class: type) -> None:
    """Register a backend class by name."""
    _REGISTRY[name] = backend_class


def get_backend(name: str, **kwargs: Any) -> Backend:
    """Get a backend instance by name.

    Args:
        name: Backend identifier (vast, modal, spartan, runpod).
        **kwargs: Passed to the backend constructor.

    Raises:
        ValueError: If backend name is unknown.
    """
    if name not in _REGISTRY:
        available = list(_REGISTRY.keys())
        raise ValueError(f"Unknown backend: {name!r}. Available: {available}")
    return _REGISTRY[name](**kwargs)


def list_backends() -> list[str]:
    """Return list of registered backend names."""
    return list(_REGISTRY.keys())


# ============================================================
# Auto-register available backends
# ============================================================

# Vast.ai — requires vastai CLI (always register, CLI check at runtime)
try:
    from rig.backend.vast import VastBackend
    register("vast", VastBackend)
except ImportError:
    pass

# Modal — requires modal SDK
try:
    from rig.backend.modal_backend import ModalBackend
    register("modal", ModalBackend)
except ImportError:
    pass

# Spartan HPC — requires SSH access (always register, SSH check at runtime)
try:
    from rig.backend.spartan import SpartanBackend
    register("spartan", SpartanBackend)
except ImportError:
    pass

# Targon — requires requests library and TARGON_API_KEY at runtime
try:
    from rig.backend.targon import TargonBackend
    register("targon", TargonBackend)
except ImportError:
    pass
