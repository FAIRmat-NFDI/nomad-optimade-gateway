"""The gateway: collects the OPTIMADE databases to serve, then builds one
FastAPI app serving them plus the index meta-database that links to them.

    gateway = OptimadeGateway(base_url="https://example.org", provider=Provider(...),
                              nomad_api_url="https://nomad-lab.eu/backend/api/v1")
    gateway.register(CalculationsApp())   # served at /calculations
    gateway.register(MofsApp())           # served at /mofs
    app = gateway.build()                 # the ASGI app: the index, at /

A database is anything with a `name`, `provider` fields and a `create_app`
method that builds its FastAPI app from what the gateway knows (where it is
served, its provider, the link back to the index, the NOMAD API all databases
share): see `Database`. `gateway.apps.NomadApp` is the one for NOMAD
databases.

`build` sees every registered database at once, so the index's links always
match what is mounted.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from fastapi import FastAPI
from optimade import __api_version__
from optimade.models import LinksResource, Provider
from optimade.models.links import LinksResourceAttributes
from optimade.server.routers import versions
from optimade.server.routers.utils import JSONAPIResponse
from pydantic import AnyHttpUrl

from gateway import IMPLEMENTATION, VERSIONED
from gateway.exception_handlers import create_exception_handlers
from gateway.routers import info_index, landing
from gateway.routers import links as links_router

__all__ = ("Database", "OptimadeGateway")

RESERVED_NAMES = frozenset(
    {"info", "links", "versions", "docs", "openapi.json", VERSIONED.strip("/")}
)
"""Paths the index, at the root, serves itself: no database may be named so."""

NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]*")
"""A database name: a single, lowercase URL path segment."""


class Database(Protocol):
    """A database the gateway serves, e.g. a `gateway.apps.NomadApp`."""

    name: str
    """URL path segment and links `id`, e.g. ``"mofs"`` -> ``/mofs/v1/...``."""

    provider: dict[str, Any]
    """The database's `Provider` fields (e.g. ``name``, ``description``,
    ``homepage``), applied over the gateway's; unset fields keep the gateway's
    values. Its name, description and homepage are also those of the index's
    link to it."""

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
        """The app, served at `base_url`, with the index at `index_base_url`;
        reporting `provider`, serving `links` (the ``root`` link back to the
        index) at ``/links``, with tracebacks in error responses if `debug`,
        and querying the NOMAD API at `nomad_api_url` if it needs to."""
        ...


@dataclass(kw_only=True)
class OptimadeGateway:
    """The databases the gateway serves, and the settings they share.

    `register` the databases, then `build` the FastAPI app: the index
    meta-database, served at the root (``/``), with each database mounted in
    it at ``/{name}``.
    """

    provider: Provider
    """The index's provider; each database's ``provider`` overrides some of
    its fields."""

    base_url: str
    """Public URL the gateway, and so its index, is served at; each database is
    at ``{base_url}/{name}``. Every URL the gateway advertises (links,
    ``available_api_versions``) is built from it, so it must be the address
    clients use."""

    nomad_api_url: str = "http://localhost:8000/api/v1"
    """Base URL of the NOMAD API every database queries. NOMAD's default
    ``api_base_path`` is ``/nomad-oasis``, so a local instance is usually at
    e.g. ``http://localhost:8000/nomad-oasis/api/v1``."""

    nomad_api_token: str | None = None
    """Optional bearer token for the NOMAD API."""

    debug: bool = False
    """Add tracebacks to error responses."""

    databases: list[Database] = field(default_factory=list, init=False)
    """The registered databases, in registration order (see `register`)."""

    def __post_init__(self) -> None:
        # An http(s) URL, without a trailing slash, so ``{base_url}/{name}``
        # needs no further care.
        self.base_url = str(AnyHttpUrl(self.base_url)).rstrip("/")

    @property
    def index_schema_url(self) -> str:
        """The index's schema URL: its own OpenAPI document."""
        return f"{self.base_url}/openapi.json"

    def register(self, database: Database) -> None:
        """Serve `database` at ``/{database.name}`` and link it from the
        index. The first one registered is the index's default database."""

        name = database.name
        if not NAME_PATTERN.fullmatch(name):
            raise ValueError(
                f"A database name must be lowercase letters, digits, '_' or '-' "
                f"(it is a URL path segment), not {name!r}."
            )
        if name in RESERVED_NAMES or name in {db.name for db in self.databases}:
            raise ValueError(f"A database cannot be named {name!r}: taken.")

        self.databases.append(database)

    def database_provider(self, database: Database) -> Provider:
        """The gateway's `provider` with `database`'s fields applied over it."""
        return Provider(
            **{**self.provider.model_dump(exclude_unset=True), **database.provider}
        )

    def build(self) -> FastAPI:
        """The FastAPI app serving the registered databases and their index."""

        if not self.databases:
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

        info = info_index.create_router(
            base_url=self.base_url,
            default_db=self.databases[0].name,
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
            landing.create_router(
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

        for db in self.databases:
            app.mount(
                f"/{db.name}",
                db.create_app(
                    base_url=f"{self.base_url}/{db.name}",
                    index_base_url=self.base_url,
                    provider=self.database_provider(db),
                    links=[self.root_link],
                    debug=self.debug,
                    nomad_api_url=self.nomad_api_url,
                    nomad_api_token=self.nomad_api_token,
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
                id=db.name,
                type="links",
                attributes=LinksResourceAttributes(
                    name=provider.name,
                    description=provider.description,
                    base_url=f"{self.base_url}/{db.name}",
                    homepage=provider.homepage,
                    link_type="child",
                ),
            )
            for db in self.databases
            for provider in [self.database_provider(db)]
        ]
