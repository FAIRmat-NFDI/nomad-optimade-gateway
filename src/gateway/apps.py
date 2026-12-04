# TODO: refactoring
"""Factories and shared helpers that build OPTIMADE FastAPI applications.

The gateway (`gateway.gateway.OptimadeGateway`) serves several OPTIMADE databases
(e.g. ``/calculations``, ``/mofs``) from one process, plus an index
meta-database that links to them. All databases share the same routers, filter parser/transformer and NOMAD
backend (`NomadGraphCollection`); what differs between them is captured
declaratively in an `OptimadeAppSpec`:

* the OPTIMADE -> NOMAD field mapping (``aliases``, ``length_aliases``,
  ``provider_fields``), read by the per-app `StructureMapper` (the *strategy*
  the shared `NomadGraphTransformer` uses to resolve field names),
* a ``filter_locked`` restricting which NOMAD entries the database exposes,
* the ``provider`` fields, ``license`` and page limits reported or applied by
  the database; the ``implementation`` is shared by all databases.

Each app is built by a factory from plain parameters (`create_database_app`
for a database, `OptimadeGateway.build` for the index), and every router and
exception handler is itself created by a factory with the values it reports:
nothing is read from ``request.app.state``. Only ``structures`` is backed by a
real collection, NOMAD, with full query support; ``links`` (fixed at start-up)
and ``references`` (always empty) are static and ignore query parameters.
"""

from dataclasses import dataclass, field
from typing import Any

import optimade
from fastapi import FastAPI
from optimade import __api_version__
from optimade.models import LinksResource, Provider, StructureResource
from optimade.server.mappers import StructureMapper
from optimade.server.routers import versions
from optimade.server.routers.utils import JSONAPIResponse
from pydantic import AnyHttpUrl

from gateway import IMPLEMENTATION, VERSIONED
from gateway.exception_handlers import create_exception_handlers
from gateway.routers import info, landing, references, structures
from gateway.routers import links as links_router
from gateway.utils.nomad_graph import NomadGraphCollection

SCHEMA_URL = f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade.json"
"""The OPTIMADE schema a database's responses report in ``meta.schema``."""


@dataclass(frozen=True)
class _OptimadeConfig:
    """What optimade's `StructureMapper` and `EntryCollection` (the base of
    `NomadGraphCollection`) read from the ``config`` they are given: they take
    such an object, not separate arguments. Nothing else uses it."""

    provider: Provider
    aliases: dict[str, dict[str, str]]
    length_aliases: dict[str, dict[str, str]]
    provider_fields: dict[str, list[str]]
    page_limit: int
    page_limit_max: int
    validate_api_response: bool = True


__all__ = (
    "SCHEMA_URL",
    "OptimadeAppSpec",
    "create_database_app",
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


def create_database_app(
    spec: OptimadeAppSpec,
    *,
    base_url: str,
    index_base_url: str,
    provider: Provider,
    debug: bool,
    nomad_api_url: str,
    nomad_api_token: str | None,
    links: list[LinksResource],
) -> FastAPI:
    """A regular OPTIMADE database app for `spec`, served at `base_url`, with
    the index at `index_base_url`; `provider` is the database's own (see
    `database_provider`) and `links` what its ``/links`` serves. Every router
    gets what it reports as arguments: the app has no ``app.state``."""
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

    reported = {"provider": provider, "implementation": IMPLEMENTATION}

    for exception, handler in create_exception_handlers(
        **reported, schema=SCHEMA_URL, debug=debug
    ):
        app.add_exception_handler(exception, handler)

    optimade_config = _OptimadeConfig(
        provider=provider,
        aliases={"structures": dict(spec.aliases)},
        length_aliases={"structures": dict(spec.length_aliases)},
        provider_fields={"structures": list(spec.provider_fields)},
        page_limit=spec.page_limit,
        page_limit_max=spec.page_limit_max,
    )
    structures_collection = NomadGraphCollection(
        name=spec.name,
        resource_cls=StructureResource,
        resource_mapper=spec.mapper_cls(optimade_config),  # type: ignore[arg-type]
        config=optimade_config,
        nomad_api_url=nomad_api_url,
        nomad_api_token=nomad_api_token,
        filter_locked=spec.filter_locked,
    )

    endpoints = {
        "links": links_router.create_router(links=links, **reported, schema=SCHEMA_URL),
        "references": references.create_router(**reported, schema=SCHEMA_URL),
        "structures": structures.create_router(
            collection=structures_collection,
            base_url=base_url,
            **reported,
            schema=SCHEMA_URL,
        ),
        "info": info.create_router(
            base_url=base_url,
            entry_types=["references", "structures"],
            license=str(AnyHttpUrl(spec.license)) if spec.license else None,
            **reported,
            schema=SCHEMA_URL,
        ),
    }

    app.include_router(
        landing.create_router(
            **reported,
            base_url=base_url,
            index_base_url=index_base_url,
            endpoints=list(endpoints),
        )
    )
    app.include_router(versions.router)
    # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
    for router in endpoints.values():
        app.include_router(router)
        app.include_router(router, prefix=VERSIONED, include_in_schema=False)
    return app
