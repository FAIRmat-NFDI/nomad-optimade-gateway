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
`gateway.index.create_index` for the index) carries its own ``state.config``, ``state.links`` and
``state.entry_collections``; ``gateway.gateway`` mounts them together. Only
``structures`` is a real collection, backed by NOMAD (optimade's router, full
query support). ``links`` (fixed at start-up) and ``references`` (always empty)
are static: the gateway's own routers serve them, without query parameters.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import optimade
from fastapi import FastAPI
from optimade.models import LinksResource, StructureResource
from optimade.server.exception_handlers import OPTIMADE_EXCEPTIONS
from optimade.server.mappers import StructureMapper
from optimade.server.mappers.entries import BaseResourceMapper
from optimade.server.routers import structures, versions
from optimade.server.routers.utils import BASE_URL_PREFIXES, JSONAPIResponse

from gateway.routers import info, landing, references
from gateway.routers import links as links_router
from gateway.utils.nomad_graph import NomadGraphCollection

if TYPE_CHECKING:  # gateway.gateway imports this module
    from gateway.gateway import ServerConfig

VERSIONED = BASE_URL_PREFIXES["major"]
"""The mandatory versioned base URL prefix, ``/vMAJOR`` (e.g. ``/v1``)."""

__all__ = (
    "OptimadeAppSpec",
    "create_database_app",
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


def create_database_app(
    spec: OptimadeAppSpec, config: "ServerConfig", links: list[LinksResource]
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
    app.state.links = links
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

    app.state.landing_endpoints = ["links", "references", "structures"]

    # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
    app.include_router(landing.router)
    app.include_router(versions.router)
    app.include_router(info.router)
    app.include_router(links_router.router)
    app.include_router(references.router)
    app.include_router(structures.router)
    app.include_router(info.router, prefix=VERSIONED, include_in_schema=False)
    app.include_router(links_router.router, prefix=VERSIONED, include_in_schema=False)
    app.include_router(references.router, prefix=VERSIONED, include_in_schema=False)
    app.include_router(structures.router, prefix=VERSIONED, include_in_schema=False)
    return app
