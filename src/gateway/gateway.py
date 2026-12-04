"""The gateway: collects the OPTIMADE databases to serve, then builds one
FastAPI app serving them plus the index meta-database that links to them.

    gateway = OptimadeGateway(base_url="https://example.org", provider=Provider(...))
    gateway.register(calculations.SPEC)   # served at /calculations
    gateway.register(mofs.SPEC)           # served at /mofs
    app = gateway.build()                 # the ASGI app: the index, at /

`build` sees every registered database at once, so the index's links always
match what is mounted.
"""

import re
from dataclasses import dataclass, field

from fastapi import FastAPI
from optimade import __api_version__
from optimade.models import LinksResource, Provider
from optimade.models.links import LinksResourceAttributes
from optimade.server.routers import versions
from optimade.server.routers.utils import JSONAPIResponse
from pydantic import AnyHttpUrl

from gateway.apps import (
    IMPLEMENTATION,
    VERSIONED,
    OptimadeAppSpec,
    create_database_app,
    database_config,
)
from gateway.exception_handlers import create_exception_handlers
from gateway.routers import index_info, landing_index
from gateway.routers import links as links_router

__all__ = ("OptimadeGateway",)

RESERVED_NAMES = frozenset(
    {"info", "links", "versions", "docs", "openapi.json", VERSIONED.strip("/")}
)
"""Paths the index, at the root, serves itself: no database may be named so."""

NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]*")
"""A database name: a single, lowercase URL path segment."""


@dataclass(kw_only=True)
class OptimadeGateway:
    """The databases the gateway serves, and the settings they share.

    `register` the databases, then `build` the FastAPI app: the index
    meta-database, served at the root (``/``), with each database mounted in
    it at ``/{spec.name}``.
    """

    provider: Provider
    """The index's provider; each database's spec overrides some of its
    fields."""

    base_url: str
    """Public URL the gateway, and so its index, is served at; each database is
    at ``{base_url}/{name}``. Every URL the gateway advertises (links,
    ``available_api_versions``) is built from it, so it must be the address
    clients use."""

    nomad_api_url: str = "http://localhost:8000/api/v1"
    """Base URL of the NOMAD API queried for entries. NOMAD's default
    ``api_base_path`` is ``/nomad-oasis``, so a local instance is usually at
    e.g. ``http://localhost:8000/nomad-oasis/api/v1``."""

    nomad_api_token: str | None = None
    """Optional bearer token for the NOMAD API."""

    debug: bool = False
    """Add tracebacks to error responses."""

    specs: list[OptimadeAppSpec] = field(default_factory=list, init=False)
    """The registered databases, in registration order (see `register`)."""

    def __post_init__(self) -> None:
        # An http(s) URL, without a trailing slash, so ``{base_url}/{name}``
        # needs no further care.
        self.base_url = str(AnyHttpUrl(self.base_url)).rstrip("/")

    @property
    def index_schema_url(self) -> str:
        """The index's schema URL: its own OpenAPI document."""
        return f"{self.base_url}/openapi.json"

    def register(self, spec: OptimadeAppSpec) -> None:
        """Serve the database `spec` at ``/{spec.name}`` and link it from the
        index. The first one registered is the index's default database."""

        if not NAME_PATTERN.fullmatch(spec.name):
            raise ValueError(
                f"A database name must be lowercase letters, digits, '_' or '-' "
                f"(it is a URL path segment), not {spec.name!r}."
            )
        if spec.name in RESERVED_NAMES or spec.name in {s.name for s in self.specs}:
            raise ValueError(f"A database cannot be named {spec.name!r}: taken.")

        self.specs.append(spec)

    def build(self) -> FastAPI:
        """The FastAPI app serving the registered databases and their index."""

        if not self.specs:
            raise ValueError("The gateway needs at least one database.")

        # Behind a proxy that strips a path prefix, run the server with
        # ``--root-path <prefix>``.
        app = FastAPI(
            title=self.provider.name,
            description=self.provider.description,
            version=__api_version__,
            docs_url=None,
            redoc_url=None,
            openapi_url="/openapi.json",
            default_response_class=JSONAPIResponse,
        )

        # The index has no ``app.state``: its error responses get their
        # ``meta`` from these arguments too.
        for exception, handler in create_exception_handlers(
            provider=self.provider,
            implementation=IMPLEMENTATION,
            schema=self.index_schema_url,
            debug=self.debug,
        ):
            app.add_exception_handler(exception, handler)

        info = index_info.create_router(
            base_url=self.base_url,
            default_db=self.specs[0].name,
            provider=self.provider,
            implementation=IMPLEMENTATION,
            schema=self.index_schema_url,
        )
        links = links_router.create_router(
            links=self.links,
            provider=self.provider,
            implementation=IMPLEMENTATION,
            schema=self.index_schema_url,
        )
        endpoints = {"links": links, "info": info}

        app.include_router(
            landing_index.create_router(
                provider=self.provider,
                implementation=IMPLEMENTATION,
                base_url=self.base_url,
                index_base_url=self.base_url,
                endpoints=list(endpoints),
            )
        )
        app.include_router(versions.router)
        # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
        for router in endpoints.values():
            app.include_router(router)
            app.include_router(router, prefix=VERSIONED, include_in_schema=False)

        for spec in self.specs:
            app.mount(
                f"/{spec.name}",
                create_database_app(
                    spec,
                    database_config(
                        spec,
                        base_url=self.base_url,
                        provider=self.provider,
                        debug=self.debug,
                        nomad_api_url=self.nomad_api_url,
                        nomad_api_token=self.nomad_api_token,
                    ),
                    links=[self.root_link],
                ),
            )
        return app

    @property
    def root_link(self) -> LinksResource:
        """The ``root`` link to the index, named after the gateway's provider."""
        return LinksResource(
            id="index",
            type="links",
            attributes=LinksResourceAttributes(
                name=self.provider.name,
                description=self.provider.description,
                base_url=self.base_url,
                homepage=self.provider.homepage,
                link_type="root",
            ),
        )

    @property
    def links(self) -> list[LinksResource]:
        """The index's links: the `root_link`, then one ``child`` link per
        registered database."""
        return [self.root_link] + [
            LinksResource(
                id=spec.name,
                type="links",
                attributes=LinksResourceAttributes(
                    name=spec.title,
                    description=spec.description,
                    base_url=f"{self.base_url}/{spec.name}",
                    # The database's own homepage, if its spec sets one.
                    homepage=spec.provider.get("homepage", self.provider.homepage),
                    link_type="child",
                ),
            )
            for spec in self.specs
        ]
