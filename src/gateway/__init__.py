"""Gateway translating between OPTIMADE and NOMAD APIs."""

from importlib.metadata import PackageNotFoundError, version

from optimade.models import Implementation
from optimade.server.routers.utils import BASE_URL_PREFIXES

try:
    __version__ = version("nomad-optimade-gateway")
except (
    PackageNotFoundError
):  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0+unknown"

VERSIONED = BASE_URL_PREFIXES["major"]
"""The mandatory versioned base URL prefix, ``/vMAJOR`` (e.g. ``/v1``)."""

IMPLEMENTATION = Implementation(
    name="OPTIMADE Translation Service for NOMAD",
    version=__version__,
    source_url="https://github.com/FAIRmat-NFDI/nomad-optimade-gateway",
    issue_tracker="https://github.com/FAIRmat-NFDI/nomad-optimade-gateway/issues",
    homepage="https://nomad-lab.eu",
    maintainer={"email": "support@nomad-lab.eu"},
)
"""This OPTIMADE implementation, reported by the index and every database (a
constant, not a setting)."""

__all__ = ["IMPLEMENTATION", "VERSIONED", "__version__"]
