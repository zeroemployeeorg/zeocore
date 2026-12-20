"""
Integrations package for zeo_core.

This package provides a framework for connecting ZeoCore to external services
and platforms, with a modular approach that allows for community contributions.
"""

import sys
from typing import TYPE_CHECKING, Any, TypeVar

from zeo_core.integrations.core.base import (
    BaseAuthProvider,
    BaseConfigProvider,
    BaseIntegrationService,
)
from zeo_core.integrations.core.protocols import (
    AuthProviderProtocol,
    ConfigProviderProtocol,
    IntegrationProtocol,
    StorageIntegrationProtocol,
)
from zeo_core.integrations.core.registry import IntegrationRegistry
from zeo_core.integrations.core.results import (
    AuthResult,
    ConfigResult,
    IntegrationLoadReport,
    IntegrationResult,
)

if TYPE_CHECKING:
    from zeo_core.integrations.boot import get_global_registry, load_integrations

T = TypeVar("T", bound=BaseIntegrationService)

_FROM_BOOT = frozenset({"get_global_registry", "load_integrations"})


def __getattr__(name: str) -> Any:  # noqa: ANN401
    """Re-export the boot API lazily.

    ``zeo_core.integrations.boot`` imports this package (for the registry), so an
    eager import of boot here made ``import zeo_core.integrations.boot`` fail with a
    circular import whenever boot was the first module imported. The names stay
    public: ``from zeo_core.integrations.core import load_integrations`` still works.
    """
    if name in _FROM_BOOT:
        from zeo_core.integrations import boot

        return getattr(boot, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def get_integration_service(service_type: type[T]) -> T | None:
    """
    Get an integration service of the specified type from the GLOBAL registry.

    NOTE: This is a convenience function. For better testability, prefer
    passing dependencies explicitly.
    """
    registry = sys.modules[__name__].get_global_registry()
    for service in registry.get_integration_by_type(service_type):
        if isinstance(service, service_type):
            return service
    return None


__all__ = [
    # Base classes
    "BaseAuthProvider",
    "BaseConfigProvider",
    "BaseIntegrationService",
    # Protocols
    "AuthProviderProtocol",
    "ConfigProviderProtocol",
    "IntegrationProtocol",
    "StorageIntegrationProtocol",
    # Results
    "AuthResult",
    "ConfigResult",
    "IntegrationResult",
    "IntegrationLoadReport",
    # Registry & Boot
    "IntegrationRegistry",
    "get_global_registry",
    "load_integrations",
    # Utility functions
    "get_integration_service",
]
