# TODO: refactoring
"""Factories and shared helpers that build OPTIMADE FastAPI applications.

The gateway (`gateway.gateway.OptimadeGateway`) serves several OPTIMADE databases
(e.g. ``/calculations``, ``/mofs``) from one process, plus an index
meta-database that links to them. All databases share the same routers, filter parser/transformer and NOMAD
backend (`NomadGraphCollection`); what differs between them is captured
declaratively in an `OptimadeAppSpec`:

* the OPTIMADE -> NOMAD field mapping (``aliases``, ``length_aliases``,
  ``provider_fields``), which the gateway puts in the database's `ServerConfig`
  for the per-app `StructureMapper` (the *strategy* the shared
  `NomadGraphTransformer` uses to resolve field names),
* a ``filter_locked`` restricting which NOMAD entries the database exposes,
* the ``provider`` fields, ``license`` and page limits reported or applied by
  the database; the ``implementation`` is shared by all databases.

The routers read everything they need from ``request.app.state``, so each
separate FastAPI app (built by `create_database_app` for a database and
`OptimadeGateway._create_index` for the index) carries its own ``state.config``, ``state.links`` and
``state.entry_collections``; ``gateway.gateway`` mounts them together. Only
``structures`` is a real collection, backed by NOMAD (optimade's router, full
query support). ``links`` (fixed at start-up) and ``references`` (always empty)
are static: the gateway's own routers serve them, without query parameters.
"""

from dataclasses import dataclass, field
from typing import Any, ClassVar

import optimade
from fastapi import FastAPI
from optimade import __api_version__
from optimade.models import Implementation, LinksResource, Provider, StructureResource
from optimade.server.exception_handlers import OPTIMADE_EXCEPTIONS
from optimade.server.mappers import StructureMapper
from optimade.server.mappers.entries import BaseResourceMapper
from optimade.server.routers import structures, versions
from optimade.server.routers.utils import BASE_URL_PREFIXES, JSONAPIResponse
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field

from gateway import __version__
from gateway.routers import info, landing, references
from gateway.routers import links as links_router
from gateway.utils.nomad_graph import NomadGraphCollection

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
fixed `ServerConfig` attribute, not a setting)."""


# What optimade (routers, mappers, entry collections, exception handlers) and
# the NOMAD collection read from ``request.app.state.config``: the gateway
# builds one per mounted app (each database, and the index).


class ServerConfig(BaseModel):
    """One mounted app's config: the gateway's settings (see `OptimadeGateway`)
    plus, for a database, what its spec sets."""

    model_config = ConfigDict(extra="forbid")

    # Set by the gateway for each mounted app.

    base_url: str
    """This app's public URL."""
    index_base_url: str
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

    is_index: bool = False

    implementation: ClassVar[Implementation] = IMPLEMENTATION
    schema_url: ClassVar[str] = (
        f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade.json"
    )
    index_schema_url: ClassVar[str] = (
        f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade_index.json"
    )
    validate_api_response: ClassVar[bool] = True
    request_delay: ClassVar[float | None] = None


__all__ = (
    "IMPLEMENTATION",
    "OptimadeAppSpec",
    "ServerConfig",
    "create_database_app",
    "database_config",
    "database_provider",
)


@dataclass(frozen=True)
class OptimadeAppSpec:
    """Everything that distinguishes one OPTIMADE database of the gateway."""

    name: str
    """URL path segment and links `id`, e.g. ``"mofs"`` -> ``/mofs/v1/...``."""

    title: str
    """Human-readable name, used in the index meta-database's links."""

    description: str

    aliases: dict[str, str]
    """OPTIMADE field name -> NOMAD search quantity, for the structures endpoint."""

    length_aliases: dict[str, str] = field(default_factory=dict)

    provider_fields: list[str] = field(default_factory=list)

    filter_locked: dict[str, Any] | None = None
    """NOMAD query criteria AND-ed with every request's filter."""

    provider: dict[str, Any] = field(default_factory=dict)
    """This database's `Provider` fields (e.g. ``name``, ``description``),
    applied over the gateway's ``provider``; unset fields keep the gateway's
    values. Keep the shared ``prefix`` unless the database's provider-specific
    fields (``_<prefix>_...``) should be named differently."""

    license: str | None = None
    """URL of the license of the database's data, reported by its ``/info``;
    an ``https://spdx.org/licenses/<id>`` URL also lists ``<id>`` in
    ``available_licenses``."""

    page_limit: int = 20
    """Default number of entries per page."""

    page_limit_max: int = 500
    """Largest page size a request may ask for."""

    mapper_cls: type[StructureMapper] = StructureMapper


def database_provider(spec: OptimadeAppSpec, provider: Provider) -> Provider:
    """The gateway's `provider` with `spec`'s fields applied over it."""
    return Provider(**{**provider.model_dump(exclude_unset=True), **spec.provider})


def database_config(
    spec: OptimadeAppSpec,
    *,
    base_url: str,
    provider: Provider,
    debug: bool,
    nomad_api_url: str,
    nomad_api_token: str | None,
) -> ServerConfig:
    """What optimade reads for the database `spec`, served at
    ``{base_url}/{spec.name}`` by a gateway (and its index) at `base_url`, with
    the gateway's `provider` and settings."""
    return ServerConfig(
        base_url=f"{base_url}/{spec.name}",
        index_base_url=base_url,
        provider=database_provider(spec, provider),
        debug=debug,
        nomad_api_url=nomad_api_url,
        nomad_api_token=nomad_api_token,
        page_limit=spec.page_limit,
        page_limit_max=spec.page_limit_max,
        license=AnyHttpUrl(spec.license) if spec.license else None,
        aliases={"structures": dict(spec.aliases)},
        length_aliases={"structures": dict(spec.length_aliases)},
        provider_fields={"structures": list(spec.provider_fields)},
    )


def create_database_app(
    spec: OptimadeAppSpec, config: ServerConfig, links: list[LinksResource]
) -> FastAPI:
    """A regular OPTIMADE database app for `spec`, with the `config` the
    gateway built for it and the `links` its ``/links`` serves."""
    optimade_tools = (
        "https://github.com/Materials-Consortia/optimade-python-tools/tree/"
        f"v{optimade.__version__}"
    )
    app = FastAPI(
        title=f"OPTIMADE API - {spec.title}",
        description=f"{spec.description}\n\nThis specification is generated using "
        f"[`optimade-python-tools`]({optimade_tools}) v{optimade.__version__}.",
        version=optimade.__api_version__,
        docs_url=f"{VERSIONED}/extensions/docs",
        openapi_url=f"{VERSIONED}/extensions/openapi.json",
        default_response_class=JSONAPIResponse,
        separate_input_output_schemas=False,
    )

    # Everything the routers read from ``request.app.state``.
    app.state.config = config
    app.state.entry_collections = {
        # NOMAD offers no OPTIMADE references: the static router serves none.
        # Listed only because optimade's `get_entries` (used for `structures`)
        # rejects the default `include=references` unless the app has a
        # `references` entry; it is never queried, as structures carry no
        # relationships.
        "references": None,
        "structures": NomadGraphCollection(
            name=spec.name,
            resource_cls=StructureResource,
            resource_mapper=spec.mapper_cls(config),
            config=config,
            filter_locked=spec.filter_locked,
        ),
    }
    app.state.base_resource_mapper = BaseResourceMapper(config)

    for exception, handler in OPTIMADE_EXCEPTIONS:
        app.add_exception_handler(exception, handler)

    # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
    app.include_router(
        landing.create_router(
            provider=config.provider,
            implementation=config.implementation,
            base_url=config.base_url,
            index_base_url=config.index_base_url,
            endpoints=["links", "references", "structures", "info"],
        )
    )
    links_routes = links_router.create_router(
        links=links,
        provider=config.provider,
        implementation=config.implementation,
        schema=config.schema_url,
    )
    app.include_router(versions.router)
    app.include_router(info.router)
    app.include_router(links_routes)
    app.include_router(references.router)
    app.include_router(structures.router)
    app.include_router(info.router, prefix=VERSIONED, include_in_schema=False)
    app.include_router(links_routes, prefix=VERSIONED, include_in_schema=False)
    app.include_router(references.router, prefix=VERSIONED, include_in_schema=False)
    app.include_router(structures.router, prefix=VERSIONED, include_in_schema=False)
    return app
