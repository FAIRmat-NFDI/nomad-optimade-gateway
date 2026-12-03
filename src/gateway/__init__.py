"""Gateway translating between OPTIMADE and NOMAD APIs."""

from importlib.metadata import PackageNotFoundError, version

from optimade.models import Implementation

try:
    __version__ = version("nomad-optimade-gateway")
except (
    PackageNotFoundError
):  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0+unknown"

IMPLEMENTATION = Implementation(
    name="OPTIMADE Translation Service for NOMAD",
    version=__version__,
    source_url="https://github.com/FAIRmat-NFDI/nomad-optimade-gateway",
    issue_tracker="https://github.com/FAIRmat-NFDI/nomad-optimade-gateway/issues",
    homepage="https://nomad-lab.eu",
    maintainer={"email": "support@nomad-lab.eu"},
)
"""This OPTIMADE implementation, reported by the index and every database
whatever the configuration says (a fixed `gateway.gateway.ServerConfig` attribute)."""

__all__ = ["IMPLEMENTATION", "__version__"]
