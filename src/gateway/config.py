"""The gateway's settings: only what the gateway and the parts of optimade it
uses (routers, mappers, entry collections, exception handlers) actually read.

Plain values passed in code (see ``app/main.py``): nothing is read from the
environment, dotenv or config files.
"""

from typing import Any, ClassVar

from optimade import __api_version__
from optimade.models import Implementation, Provider
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field

from gateway import IMPLEMENTATION

__all__ = ("IndexConfig", "ServerConfig")


class ServerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Deployment settings.

    base_url: str | None = Field(
        None,
        description="Public URL the gateway is served at; each database is at "
        "``{base_url}/{name}`` and the index at ``{base_url}/index``.",
    )
    provider: Provider = Field(
        description="The index's provider; each database's spec overrides some "
        "of its fields.",
    )
    debug: bool = Field(False, description="Add tracebacks to error responses.")
    nomad_api_url: str = Field(
        "http://localhost:8000/api/v1",
        description="Base URL of the NOMAD API queried for entries. NOMAD's "
        "default `api_base_path` is `/nomad-oasis`, so a local instance is "
        "usually at e.g. 'http://localhost:8000/nomad-oasis/api/v1'.",
    )
    nomad_api_token: str | None = Field(
        None, description="Optional bearer token for the NOMAD API."
    )

    # Set per database (or for the index) by the gateway, not by deployments.

    page_limit: int = 20
    """Default number of entries per page, from the database's spec."""
    page_limit_max: int = 500
    """Largest page size allowed, from the database's spec."""
    license: AnyHttpUrl | None = None
    """The database's data license, from its spec; none for the index."""
    index_base_url: str | None = None
    """``{base_url}/index``, where the gateway mounts the index."""
    default_db: str | None = None
    aliases: dict[str, dict[str, str]] = Field(default_factory=dict)
    length_aliases: dict[str, dict[str, str]] = Field(default_factory=dict)
    provider_fields: dict[str, list[str | dict[str, Any]]] = Field(default_factory=dict)

    # Fixed: read by optimade, never changed by the gateway.

    is_index: ClassVar[bool] = False
    implementation: ClassVar[Implementation] = IMPLEMENTATION
    schema_url: ClassVar[str] = (
        f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade.json"
    )
    index_schema_url: ClassVar[str] = (
        f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade_index.json"
    )
    validate_api_response: ClassVar[bool] = True
    request_delay: ClassVar[float | None] = None
    custom_landing_page: ClassVar[str | None] = None


class IndexConfig(ServerConfig):
    """The index meta-database's config: a `ServerConfig` that is the index."""

    is_index: ClassVar[bool] = True
