"""Factories that build OPTIMADE FastAPI applications.

The gateway serves several OPTIMADE databases (e.g. ``/structures``, ``/mofs``)
from one process, plus an index meta-database at the root that links to them.
All databases share the same routers, filter parser/transformer and NOMAD
backend (`NomadGraphCollection`); what differs between them is captured
declaratively in an `OptimadeAppSpec`:

* the OPTIMADE -> NOMAD field mapping (``aliases``, ``length_aliases``,
  ``provider_fields``), which ends up in the per-app `ServerConfig` and is read
  by the per-app `StructureMapper` (the *strategy* the shared
  `NomadGraphTransformer` uses to resolve field names), and
* a ``filter_locked`` restricting which NOMAD entries the database exposes.

All endpoints use optimade's own routers, which read everything they need
from ``request.app.state``, so each separate FastAPI app built here carries its
own ``state.config`` and ``state.entry_collections``; ``app/main.py`` mounts
them together. ``structures`` is backed by NOMAD; ``links`` and ``references``
are small in-memory collections filled at start-up (`InMemoryCollection`),
with optimade's full filter support.
"""

from dataclasses import dataclass, field
from typing import Any

import optimade
from fastapi import FastAPI
from optimade.models import (
    LinksResource,
    ReferenceResource,
    StructureResource,
)
from optimade.server.exception_handlers import OPTIMADE_EXCEPTIONS
from optimade.server.mappers import LinksMapper, ReferenceMapper, StructureMapper
from optimade.server.mappers.entries import BaseResourceMapper
from optimade.server.routers import (
    index_info,
    info,
    landing,
    links,
    references,
    structures,
    versions,
)
from optimade.server.routers.utils import BASE_URL_PREFIXES, JSONAPIResponse

from app.config import ServerConfig
from app.server.entry_collections.in_memory import InMemoryCollection
from app.server.entry_collections.nomad_graph import NomadGraphCollection

__all__ = ("OptimadeAppSpec", "create_database_app", "create_index_app")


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
                "index_base_url": base.base_url or base.index_base_url,
                "is_index": False,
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


def _new_app(config: ServerConfig, title: str, description: str) -> FastAPI:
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
    for exception, handler in OPTIMADE_EXCEPTIONS:
        app.add_exception_handler(exception, handler)
    return app


def _include_versioned(app: FastAPI, *routers) -> None:
    """Serve routers at the unversioned and the mandatory ``/vMAJOR`` base URL."""
    for router in routers:
        app.include_router(router)
    for router in routers:
        app.include_router(
            router, prefix=BASE_URL_PREFIXES["major"], include_in_schema=False
        )


def _link(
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


def _root_link(config: ServerConfig) -> dict[str, Any]:
    return _link(
        id="index",
        name=config.provider.name,
        description="Index meta-database of the NOMAD OPTIMADE gateway",
        base_url=config.index_base_url,
        homepage=config.provider.homepage,
        link_type="root",
    )


def create_database_app(spec: OptimadeAppSpec, base_config: ServerConfig) -> FastAPI:
    """Build a regular OPTIMADE database application for one `spec`."""
    config = spec.config(base_config)

    _optimade_tools = f"https://github.com/Materials-Consortia/optimade-python-tools/tree/v{optimade.__version__}"
    app = _new_app(
        config,
        title=f"OPTIMADE API - {spec.title}",
        description=f"{spec.description}\n\nThis specification is generated using "
        f"[`optimade-python-tools`]({_optimade_tools}) v{optimade.__version__}.",
    )

    app.state.entry_collections = {
        "links": InMemoryCollection(
            LinksResource,
            LinksMapper(config),
            config,
            [_root_link(config)] if config.index_base_url else [],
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
    }
    app.state.base_resource_mapper = BaseResourceMapper(config)

    app.include_router(landing.router)
    app.include_router(versions.router)
    _include_versioned(
        app, info.router, links.router, references.router, structures.router
    )
    return app


def create_index_app(
    specs: list[OptimadeAppSpec], base_config: ServerConfig
) -> FastAPI:
    """Build the index meta-database, linking to one child database per spec.

    The database apps themselves are built separately (`create_database_app`)
    and mounted next to the index in ``app/main.py``.
    """
    if not specs:
        raise ValueError("The index meta-database needs at least one database.")

    config = base_config.model_copy(
        update={
            "is_index": True,
            "index_base_url": base_config.base_url or base_config.index_base_url,
            "default_db": specs[0].name,
        }
    )

    app = _new_app(
        config,
        title="OPTIMADE API - index meta-database",
        description="Index meta-database of the NOMAD OPTIMADE gateway, linking "
        "to the OPTIMADE databases it serves: "
        + ", ".join(f"`{spec.name}`" for spec in specs)
        + ".",
    )
    index_links = [_root_link(config)] + [
        _link(
            id=spec.name,
            name=spec.title,
            description=spec.description,
            base_url=spec.base_url(base_config),
            homepage=config.provider.homepage,
            link_type="child",
        )
        for spec in specs
    ]
    app.state.entry_collections = {
        "links": InMemoryCollection(
            LinksResource, LinksMapper(config), config, index_links
        ),
        # Never served by the index, but optimade's `get_entries` resolves the
        # default `include=references` against the app's collections.
        "references": InMemoryCollection(
            ReferenceResource, ReferenceMapper(config), config
        ),
    }
    app.state.base_resource_mapper = BaseResourceMapper(config)

    app.include_router(landing.router)
    app.include_router(versions.router)
    _include_versioned(app, index_info.router, links.router)
    return app
