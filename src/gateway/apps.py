# TODO: refactoring
"""The NOMAD-backed OPTIMADE database apps the gateway mounts.

The gateway (`gateway.gateway.OptimadeGateway`) mounts any `Database`; this
module provides the one for NOMAD databases, `NomadApp`. All NOMAD databases
(e.g. ``/calculations``, ``/mofs``) share the same routers, filter
parser/transformer and NOMAD backend (`NomadGraphCollection`); each is a
subclass of `NomadApp` setting what differs as class attributes:

* the OPTIMADE -> NOMAD field mapping (``aliases``, ``length_aliases``,
  ``provider_fields``), read by the per-app `StructureMapper` (the *strategy*
  the shared `NomadGraphTransformer` uses to resolve field names),
* a ``filter_locked`` restricting which NOMAD entries the database exposes,
* the ``license`` and page limits reported or applied by the database.

and overriding its methods for anything more, e.g.
`NomadApp.create_structures_collection` for a different collection.

Every router and exception handler is created by a factory with the values it
reports: nothing is read from ``request.app.state``. Only ``structures`` is
backed by a real collection, NOMAD, with full query support; ``links`` (fixed
at start-up) and ``references`` (always empty) are static and ignore query
parameters.
"""

from dataclasses import dataclass
from typing import Any

import optimade
from fastapi import FastAPI
from optimade import __api_version__
from optimade.models import LinksResource, Provider, StructureResource
from optimade.server.entry_collections import EntryCollection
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
class OptimadeConfig:
    """What optimade's `StructureMapper` and `EntryCollection` (the base of
    `NomadGraphCollection`) read from the ``config`` they are given: they take
    such an object, not separate arguments; `NomadApp.create_structures_collection`
    gets it to build them."""

    provider: Provider
    aliases: dict[str, dict[str, str]]
    length_aliases: dict[str, dict[str, str]]
    provider_fields: dict[str, list[str]]
    page_limit: int
    page_limit_max: int
    validate_api_response: bool = True


__all__ = (
    "SCHEMA_URL",
    "NomadApp",
    "OptimadeConfig",
)


class NomadApp:
    """A NOMAD database, for `gateway.gateway.OptimadeGateway.register`: builds its OPTIMADE
    app (a `gateway.gateway.Database`).

    Subclass it per database: set `name`, `provider` and the class attributes
    below, and override methods, e.g. `create_structures_collection`, to
    customise more. Assign new dicts and lists in a subclass; never mutate the
    inherited ones.
    """

    name: str
    """URL path segment and links `id`, e.g. ``"mofs"`` -> ``/mofs/v1/...``."""

    provider: dict[str, Any] = {}
    """This database's `Provider` fields (e.g. ``name``, ``description``,
    ``homepage``), applied over the gateway's; unset fields keep the gateway's
    values. Keep the shared ``prefix`` unless the database's provider-specific
    fields (``_<prefix>_...``) should be named differently."""

    aliases: dict[str, str] = {}
    """OPTIMADE field name -> NOMAD search quantity, for the structures endpoint."""

    length_aliases: dict[str, str] = {}

    provider_fields: list[str] = []

    filter_locked: dict[str, Any] | None = None
    """NOMAD query criteria AND-ed with every request's filter."""

    license: str | None = None
    """URL of the license of the database's data, reported by its ``/info``;
    an ``https://spdx.org/licenses/<id>`` URL also lists ``<id>`` in
    ``available_licenses``."""

    page_limit: int = 20
    """Default number of entries per page."""

    page_limit_max: int = 500
    """Largest page size a request may ask for."""

    mapper_cls: type[StructureMapper] = StructureMapper

    def create_structures_collection(
        self,
        config: OptimadeConfig,
        *,
        nomad_api_url: str,
        nomad_api_token: str | None,
    ) -> EntryCollection:
        """The collection ``/structures`` serves: by default NOMAD's, at
        `nomad_api_url`, through a `mapper_cls` mapper and restricted by
        `filter_locked`."""
        return NomadGraphCollection(
            name="structures",
            resource_cls=StructureResource,
            resource_mapper=self.mapper_cls(config),  # type: ignore[arg-type]
            config=config,
            nomad_api_url=nomad_api_url,
            nomad_api_token=nomad_api_token,
            filter_locked=self.filter_locked,
        )

    def create_app(
        self,
        *,
        base_url: str,
        index_base_url: str,
        provider: Provider,
        links: list[LinksResource],
        debug: bool,
        nomad_api_url: str,
        nomad_api_token: str | None,
    ) -> FastAPI:
        """The database's OPTIMADE app, served at `base_url`, with the index
        at `index_base_url`; `provider` is the database's own, `links` what
        its ``/links`` serves and `nomad_api_url` the NOMAD API it queries. Every router gets what it reports as arguments:
        the app has no ``app.state``."""
        optimade_tools = (
            "https://github.com/Materials-Consortia/optimade-python-tools/tree/"
            f"v{optimade.__version__}"
        )
        app = FastAPI(
            title=f"OPTIMADE API - {provider.name}",
            description=f"{provider.description}\n\nThis specification is generated using "
            f"[`optimade-python-tools`]({optimade_tools}) v{optimade.__version__}.",
            version=optimade.__api_version__,
            docs_url="/docs",
            openapi_url="/openapi.json",
            default_response_class=JSONAPIResponse,
            separate_input_output_schemas=False,
        )

        reported = {"provider": provider, "implementation": IMPLEMENTATION}

        for exception, handler in create_exception_handlers(
            **reported, schema=SCHEMA_URL, debug=debug
        ):
            app.add_exception_handler(exception, handler)

        optimade_config = OptimadeConfig(
            provider=provider,
            aliases={"structures": dict(self.aliases)},
            length_aliases={"structures": dict(self.length_aliases)},
            provider_fields={"structures": list(self.provider_fields)},
            page_limit=self.page_limit,
            page_limit_max=self.page_limit_max,
        )
        structures_collection = self.create_structures_collection(
            optimade_config,
            nomad_api_url=nomad_api_url,
            nomad_api_token=nomad_api_token,
        )

        endpoints = {
            "links": links_router.create_router(
                links=links, **reported, schema=SCHEMA_URL
            ),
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
                license=str(AnyHttpUrl(self.license)) if self.license else None,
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
