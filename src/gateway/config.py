from typing import Annotated, Any

from optimade.models import Implementation, Provider
from optimade.server.config import ServerConfig as OptimadeConfig
from pydantic import Field

from gateway import __version__


class ServerConfig(OptimadeConfig):
    implementation: Annotated[
        Implementation,
        Field(
            description="Introspective information about this OPTIMADE "
            "implementation, shared by the index and every database."
        ),
    ] = Implementation(
        name="OPTIMADE Translation Service for NOMAD",
        version=__version__,
        source_url="https://github.com/fekad/optimade-python-tools",
        issue_tracker="https://github.com/fekad/optimade-python-tools/issues",
        homepage="https://nomad-lab.eu",
        maintainer={"email": "support@nomad-lab.eu"},
    )

    provider: Annotated[
        Provider,
        Field(
            description=(
                "The gateway's provider, reported by the index meta-database and "
                "used by every database unless its spec overrides some fields."
            )
        ),
    ] = Provider(
        prefix="nomad",
        name="NOMAD Repository and Archive",
        description="NOMAD (Novel Materials Discovery) Laboratory data repository "
        "for computational materials science",
        homepage="https://nomad-lab.eu",
    )

    nomad_base_url: Annotated[
        str,
        Field(
            description=(
                "Base URL of the NOMAD API to query through the `nomad_graph` "
                "database backend. Note NOMAD's default `api_base_path` is "
                "`/nomad-oasis` (nomad.config.models.config.Config.api_base_path), "
                "e.g. 'http://localhost:8000/nomad-oasis/api/v1' - confirmed against "
                "a live instance, not just '/api/v1'."
            )
        ),
    ] = "http://localhost:8000/api/v1"

    nomad_api_token: Annotated[
        str | None,
        Field(
            description=(
                "Optional bearer token used to authenticate against `nomad_base_url` "
                "when using the `nomad_graph` database backend."
            )
        ),
    ] = None


def load_config(**defaults: Any) -> ServerConfig:
    """The gateway's `ServerConfig`, read as usual from ``OPTIMADE_*`` environment
    variables (and the file named by ``OPTIMADE_CONFIG_FILE``, if any), with
    `defaults` used for every setting neither of them gives.

    Passing `defaults` to `ServerConfig` directly would instead override the
    environment, which takes lower priority than constructor arguments.
    """
    config = ServerConfig()
    configured = config.model_dump(include=config.model_fields_set)
    return ServerConfig(**{**defaults, **configured})
