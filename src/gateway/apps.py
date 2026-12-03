"""Factories and shared helpers that build OPTIMADE FastAPI applications.

The gateway (`gateway.gateway.OptimadeGateway`) serves several OPTIMADE databases
(e.g. ``/calculations``, ``/mofs``) from one process, plus an index
meta-database that links to them. All databases share the same routers, filter parser/transformer and NOMAD
backend (`NomadGraphCollection`); what differs between them is captured
declaratively in an `OptimadeAppSpec`:

* the OPTIMADE -> NOMAD field mapping (``aliases``, ``length_aliases``,
  ``provider_fields``), which ends up in the per-app `ServerConfig` and is read
  by the per-app `StructureMapper` (the *strategy* the shared
  `NomadGraphTransformer` uses to resolve field names),
* a ``filter_locked`` restricting which NOMAD entries the database exposes, and
* the ``provider`` metadata reported in each response's ``meta``; the
  ``implementation`` is shared by all databases.

All endpoints use optimade's own routers, which read everything they need
from ``request.app.state``, so each separate FastAPI app (built by
`build_optimade_app`, for databases through `create_database_app`) carries its
own ``state.config`` and ``state.entry_collections``; ``gateway.gateway`` mounts
them together. Their ``structures`` are backed by NOMAD; ``links`` and ``references``
are small in-memory collections filled at start-up (`InMemoryCollection`),
with optimade's full filter support.
"""

from dataclasses import dataclass, field
from typing import Any

import optimade
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse
from optimade.models import (
    LinksResource,
    ReferenceResource,
    StructureResource,
)
from optimade.models.optimade_json import Provider
from optimade.server.entry_collections import EntryCollection
from optimade.server.exception_handlers import OPTIMADE_EXCEPTIONS
from optimade.server.mappers import LinksMapper, ReferenceMapper, StructureMapper
from optimade.server.mappers.entries import BaseResourceMapper
from optimade.server.routers import (
    links,
    references,
    structures,
    versions,
)
from optimade.server.routers.landing import render_landing_page
from optimade.server.routers.utils import BASE_URL_PREFIXES, JSONAPIResponse
from pydantic import AnyHttpUrl

from gateway.config import ServerConfig
from gateway.routers import info
from gateway.utils.in_memory import InMemoryCollection
from gateway.utils.nomad_graph import NomadGraphCollection

__all__ = (
    "INDEX_PATH",
    "OptimadeAppSpec",
    "build_optimade_app",
    "create_database_app",
    "index_base_url",
    "link_entry",
    "root_link",
)


INDEX_PATH = "index"
"""Where the gateway mounts the index meta-database; no database may use it."""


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
    applied over the config's shared ``provider``; unset fields keep the shared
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

    def base_url(self, config: ServerConfig) -> str | None:
        if not config.base_url:
            return None
        return f"{config.base_url.rstrip('/')}/{self.name}"

    def config(self, base: ServerConfig) -> ServerConfig:
        """The shared config with this database's mapping and URLs applied."""
        return base.model_copy(
            update={
                "base_url": self.base_url(base),
                "index_base_url": index_base_url(base),
                "page_limit": self.page_limit,
                "page_limit_max": self.page_limit_max,
                "license": AnyHttpUrl(self.license) if self.license else None,
                "provider": Provider(
                    **{
                        **base.provider.model_dump(exclude_unset=True),
                        **self.provider,
                    }
                ),
                "aliases": {**base.aliases, "structures": dict(self.aliases)},
                "length_aliases": {
                    **base.length_aliases,
                    "structures": dict(self.length_aliases),
                },
                "provider_fields": {
                    **base.provider_fields,
                    "structures": list(self.provider_fields),
                },
            }
        )


def index_base_url(config: ServerConfig) -> str | None:
    """The index meta-database's URL, ``{base_url}/{INDEX_PATH}``, where the
    gateway mounts it; `None` without a ``base_url``."""
    if not config.base_url:
        return None
    return f"{config.base_url.rstrip('/')}/{INDEX_PATH}"


def build_optimade_app(
    config: ServerConfig,
    *,
    title: str,
    description: str,
    entry_collections: dict[str, EntryCollection],
    routers: list[APIRouter],
    landing_collections: list[str] | None = None,
) -> FastAPI:
    """An OPTIMADE app with the gateway's shared settings, ``state`` and
    exception handlers, serving `routers` at the unversioned and the mandatory
    ``/vMAJOR`` base URL.

    The landing page lists the endpoints of `landing_collections` (default:
    every entry collection), plus ``info``.
    """
    app = FastAPI(
        title=title,
        description=description,
        version=optimade.__api_version__,
        docs_url=f"{BASE_URL_PREFIXES['major']}/extensions/docs",
        openapi_url=f"{BASE_URL_PREFIXES['major']}/extensions/openapi.json",
        default_response_class=JSONAPIResponse,
        separate_input_output_schemas=False,
    )
    app.state.config = config
    app.state.entry_collections = entry_collections
    app.state.base_resource_mapper = BaseResourceMapper(config)
    for exception, handler in OPTIMADE_EXCEPTIONS:
        app.add_exception_handler(exception, handler)

    landing_page_collections = {
        name: entry_collections[name]
        for name in (landing_collections or entry_collections)
    }

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def landing(request: Request) -> HTMLResponse:
        return render_landing_page(config, landing_page_collections, str(request.url))

    app.include_router(versions.router)
    for router in routers:
        app.include_router(router)
    for router in routers:
        app.include_router(
            router, prefix=BASE_URL_PREFIXES["major"], include_in_schema=False
        )
    return app


def link_entry(
    id: str, name: str, description: str, base_url: str | None, homepage, link_type: str
) -> dict[str, Any]:
    """A links entry in the flat form optimade's `LinksMapper` reads back."""
    return {
        "id": id,
        "type": "links",
        "name": name,
        "description": description,
        "base_url": base_url,
        "homepage": str(homepage) if homepage else None,
        "link_type": link_type,
    }


def root_link(index_url: str | None, provider: Provider) -> dict[str, Any]:
    """The ``root`` link to the index meta-database at `index_url`, named after
    the gateway's shared `provider` (not a database's own)."""
    return link_entry(
        id="index",
        name=provider.name,
        description="Index meta-database of the NOMAD OPTIMADE gateway",
        base_url=index_url,
        homepage=provider.homepage,
        link_type="root",
    )


def create_database_app(spec: OptimadeAppSpec, base_config: ServerConfig) -> FastAPI:
    """Build a regular OPTIMADE database application for one `spec`."""
    config = spec.config(base_config)

    _optimade_tools = f"https://github.com/Materials-Consortia/optimade-python-tools/tree/v{optimade.__version__}"
    return build_optimade_app(
        config,
        title=f"OPTIMADE API - {spec.title}",
        description=f"{spec.description}\n\nThis specification is generated using "
        f"[`optimade-python-tools`]({_optimade_tools}) v{optimade.__version__}.",
        entry_collections={
            "links": InMemoryCollection(
                LinksResource,
                LinksMapper(config),
                config,
                [root_link(config.index_base_url, base_config.provider)]
                if config.index_base_url
                else [],
            ),
            # NOMAD offers no OPTIMADE references: served empty.
            "references": InMemoryCollection(
                ReferenceResource, ReferenceMapper(config), config
            ),
            "structures": NomadGraphCollection(
                name=spec.name,
                resource_cls=StructureResource,
                resource_mapper=spec.mapper_cls(config),
                config=config,
                filter_locked=spec.filter_locked,
            ),
        },
        routers=[info.router, links.router, references.router, structures.router],
    )
