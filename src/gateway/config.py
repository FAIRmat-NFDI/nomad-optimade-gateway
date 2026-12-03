"""The gateway's settings: only what the gateway and the parts of optimade it
uses (routers, mappers, entry collections, exception handlers) actually read.

Keyword arguments are defaults: ``OPTIMADE_*`` environment variables override
them, e.g. ``OPTIMADE_BASE_URL`` or ``OPTIMADE_PROVIDER__NAME``.
"""

from typing import Any, ClassVar

from optimade import __api_version__
from optimade.models import Implementation, Provider
from pydantic import AnyHttpUrl, Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from gateway import IMPLEMENTATION

__all__ = ("ServerConfig",)


class ServerConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="optimade_", env_nested_delimiter="__", extra="ignore"
    )

    # Deployment settings.

    base_url: str | None = Field(
        None,
        description="Public URL the gateway is served at; each database is at "
        "``{base_url}/{name}`` and the index at ``{base_url}/index``.",
    )
    index_base_url: str | None = Field(
        None,
        description="The index meta-database's URL; only used when `base_url` "
        "is not set.",
    )
    root_path: str | None = Field(
        None,
        description="ASGI root path, when a proxy serves the gateway under a "
        "path prefix it strips.",
    )
    provider: Provider = Field(
        description="The index's provider; each database's spec overrides some "
        "of its fields.",
    )
    license: AnyHttpUrl | None = Field(
        None, description="URL of the license of the served data."
    )
    page_limit: int = Field(20, description="Default number of entries per page.")
    page_limit_max: int = Field(500, description="Largest page size allowed.")
    debug: bool = Field(False, description="Add tracebacks to error responses.")
    nomad_base_url: str = Field(
        "http://localhost:8000/api/v1",
        description="Base URL of the NOMAD API queried for entries. NOMAD's "
        "default `api_base_path` is `/nomad-oasis`, so a local instance is "
        "usually at e.g. 'http://localhost:8000/nomad-oasis/api/v1'.",
    )
    nomad_api_token: str | None = Field(
        None, description="Optional bearer token for the NOMAD API."
    )

    # Set per database (or for the index) by the gateway, not by deployments.

    is_index: bool = False
    default_db: str | None = None
    aliases: dict[str, dict[str, str]] = Field(default_factory=dict)
    length_aliases: dict[str, dict[str, str]] = Field(default_factory=dict)
    provider_fields: dict[str, list[str | dict[str, Any]]] = Field(default_factory=dict)

    # Fixed: read by optimade, never changed by the gateway.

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

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Environment first, so keyword arguments are only defaults.
        return (env_settings, init_settings)
