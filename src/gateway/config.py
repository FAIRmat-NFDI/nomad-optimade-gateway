"""What optimade (routers, mappers, entry collections, exception handlers) and
the NOMAD collection read from ``request.app.state.config``.

Internal: `OptimadeGateway` builds one per mounted app (each database, and the
index) from its own settings and the database's spec. Nothing is read from the
environment, dotenv or config files.
"""

from typing import Any, ClassVar

from optimade import __api_version__
from optimade.models import Implementation, Provider
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field

from gateway import IMPLEMENTATION

__all__ = ("IndexConfig", "ServerConfig")


class ServerConfig(BaseModel):
    """One mounted app's config: the gateway's settings (see `OptimadeGateway`)
    plus, for a database, what its spec sets."""

    model_config = ConfigDict(extra="forbid")

    # Set by the gateway for each mounted app.

    base_url: str | None
    """This app's public URL."""
    index_base_url: str | None
    """The index's public URL."""
    provider: Provider
    debug: bool
    nomad_api_url: str
    nomad_api_token: str | None
    page_limit: int = 20
    page_limit_max: int = 500
    license: AnyHttpUrl | None = None
    default_db: str | None = None
    """The index's default database."""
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
