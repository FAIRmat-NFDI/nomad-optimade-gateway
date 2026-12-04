"""The gateway: collects the OPTIMADE databases to serve, then builds one
FastAPI app serving them plus the index meta-database that links to them.

    gateway = OptimadeGateway(base_url="https://example.org", provider={...})
    gateway.register(calculations.SPEC)   # served at /calculations
    gateway.register(mofs.SPEC)           # served at /mofs
    app = gateway.build()                 # the ASGI app: the index, at /

`build` sees every registered database at once, so the index's links always
match what is mounted.
"""

from typing import Any

from fastapi import FastAPI
from optimade.models import LinksResource, Provider
from optimade.models.links import LinksResourceAttributes
from optimade.server.exception_handlers import OPTIMADE_EXCEPTIONS
from optimade.server.routers import versions
from optimade.server.routers.utils import JSONAPIResponse
from pydantic import AnyHttpUrl

from gateway.apps import (
    IMPLEMENTATION,
    VERSIONED,
    OptimadeAppSpec,
    create_database_app,
    database_config,
    database_provider,
)
from gateway.routers import index_info, landing_index
from gateway.routers import links as links_router

__all__ = ("OptimadeGateway",)


class OptimadeGateway:
    """The databases the gateway serves, and the settings they share.

    `register` the databases, then `build` the FastAPI app: the index
    meta-database, served at the root (``/``), with each database mounted in
    it at ``/{spec.name}``.
    """

    def __init__(
        self,
        *,
        provider: Provider | dict[str, Any],
        base_url: str,
        nomad_api_url: str = "http://localhost:8000/api/v1",
        nomad_api_token: str | None = None,
        debug: bool = False,
    ) -> None:
        self.provider = Provider.model_validate(provider)
        """The index's provider; each database's spec overrides some of its
        fields."""

        # Validated (an http(s) URL), so a missing or malformed one fails here.
        self.base_url = str(AnyHttpUrl(base_url)).rstrip("/")
        """Public URL the gateway, and so its index, is served at; each
        database is at ``{base_url}/{name}``. Every URL
        the gateway advertises (links, ``available_api_versions``) is built
        from it, so it must be the address clients use."""

        self.nomad_api_url = nomad_api_url
        """Base URL of the NOMAD API queried for entries. NOMAD's default
        ``api_base_path`` is ``/nomad-oasis``, so a local instance is usually
        at e.g. ``http://localhost:8000/nomad-oasis/api/v1``."""

        self.nomad_api_token = nomad_api_token
        """Optional bearer token for the NOMAD API."""

        self.debug = debug
        """Add tracebacks to error responses."""

        self.specs: list[OptimadeAppSpec] = []
        """The registered databases, in registration order."""

        # TODO: replace with the local one
        self.index_schema_url = (
            "https://schemas.optimade.org/openapi/v1/optimade_index.json"
        )

    def register(self, spec: OptimadeAppSpec) -> None:
        """Serve the database `spec` at ``/{spec.name}`` and link it from the
        index. The first one registered is the index's default database."""

        # The index, at the root, serves these paths itself.
        reserved = {"info", "links", "versions", VERSIONED.strip("/")}
        if spec.name in reserved or spec.name in {s.name for s in self.specs}:
            raise ValueError(f"A database cannot be named {spec.name!r}: taken.")

        self.specs.append(spec)

    def build(self) -> FastAPI:
        """The FastAPI app serving the registered databases and their index."""

        if not self.specs:
            raise ValueError("The gateway needs at least one database.")

        # Behind a proxy that strips a path prefix, run the server with
        # ``--root-path <prefix>``.

        app = FastAPI(
            docs_url=None,
            redoc_url=None,
            openapi_url=None,
            default_response_class=JSONAPIResponse,
        )

        for exception, handler in OPTIMADE_EXCEPTIONS:
            app.add_exception_handler(exception, handler)

        index_links = [self.root_link] + [
            LinksResource(
                id=spec.name,
                type="links",
                attributes=LinksResourceAttributes(
                    name=spec.title,
                    description=spec.description,
                    base_url=f"{self.base_url}/{spec.name}",
                    homepage=database_provider(spec, self.provider).homepage,
                    link_type="child",
                ),
            )
            for spec in self.specs
        ]

        # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
        app.include_router(
            landing_index.create_router(
                provider=self.provider,
                implementation=IMPLEMENTATION,
                base_url=self.base_url,
                index_base_url=self.base_url,
                endpoints=["links", "info"],
            )
        )
        info = index_info.create_router(
            base_url=self.base_url,
            default_db=self.specs[0].name,
            provider=self.provider,
            implementation=IMPLEMENTATION,
            schema=self.index_schema_url,
        )
        links = links_router.create_router(
            links=index_links,
            provider=self.provider,
            implementation=IMPLEMENTATION,
            schema=self.index_schema_url,
        )
        app.include_router(versions.router)
        app.include_router(info)
        app.include_router(links)

        app.include_router(info, prefix=VERSIONED, include_in_schema=False)
        app.include_router(links, prefix=VERSIONED, include_in_schema=False)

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
                description="Index meta-database of the NOMAD OPTIMADE gateway",
                base_url=self.base_url,
                homepage=self.provider.homepage,
                link_type="root",
            ),
        )
