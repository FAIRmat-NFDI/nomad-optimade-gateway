"""The gateway: one FastAPI app serving several OPTIMADE databases plus the
index meta-database that links to them.

    gateway = OptimadeGateway(CONFIG)
    gateway.register(calculations.SPEC)   # mounted at /calculations
    gateway.register(mofs.SPEC)           # mounted at /mofs

The index (``/index``) is built from the registered databases the first time
it is needed (at start-up, or on its first request), so its links always match
what is mounted; databases must therefore be registered before then.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from optimade.models import LinksResource, ReferenceResource
from optimade.server.mappers import LinksMapper, ReferenceMapper
from optimade.server.routers import index_info, links
from starlette.types import Receive, Scope, Send

from gateway import IMPLEMENTATION
from gateway.apps import (
    OptimadeAppSpec,
    build_optimade_app,
    create_database_app,
    index_base_url,
    link_entry,
    root_link,
)
from gateway.config import ServerConfig
from gateway.utils.in_memory import InMemoryCollection

__all__ = ("OptimadeGateway",)

INDEX_PATH = "index"


@asynccontextmanager
async def _lifespan(gateway: "OptimadeGateway") -> AsyncIterator[None]:
    # Build the index at start-up, so a misconfiguration (e.g. no database
    # registered) fails there rather than on the first request.
    gateway.index  # noqa: B018
    yield


class OptimadeGateway(FastAPI):
    """A FastAPI app that mounts each registered database at ``/{spec.name}``
    and an index meta-database linking to them at ``/index``; ``/`` redirects
    to the index. It has no docs of its own: each mounted app has its own.
    """

    def __init__(self, config: ServerConfig) -> None:
        super().__init__(
            root_path=config.root_path or "",
            docs_url=None,
            redoc_url=None,
            openapi_url=None,
            lifespan=_lifespan,
        )
        # The implementation is the gateway's own, not a setting.
        self.config = config.model_copy(update={"implementation": IMPLEMENTATION})
        self.databases: dict[str, FastAPI] = {}
        """The registered databases' apps, by name, in registration order."""
        self._specs: list[OptimadeAppSpec] = []
        self._index: FastAPI | None = None

        self.add_api_route("/", self._redirect_to_index, include_in_schema=False)
        self.mount(f"/{INDEX_PATH}", self._serve_index)

    def register(self, spec: OptimadeAppSpec) -> FastAPI:
        """Build the database app for `spec`, mount it at ``/{spec.name}`` and
        link it from the index. The first one registered is the index's default
        database. Returns the database app."""
        if self._index is not None:
            raise RuntimeError(
                f"Cannot register {spec.name!r}: the index has already been "
                "built, so it would not link to it."
            )
        if spec.name == INDEX_PATH or spec.name in self.databases:
            raise ValueError(f"A database cannot be named {spec.name!r}: taken.")

        app = create_database_app(spec, self.config)
        self.mount(f"/{spec.name}", app)
        self.databases[spec.name] = app
        self._specs.append(spec)
        return app

    @property
    def index(self) -> FastAPI:
        """The index meta-database, built on first use from the databases
        registered so far."""
        if self._index is None:
            self._index = self._create_index()
        return self._index

    def _create_index(self) -> FastAPI:
        """Build the index meta-database, linking to one child database per
        registered spec; the first is the default database."""
        if not self._specs:
            raise ValueError("The index meta-database needs at least one database.")

        config = self.config.model_copy(
            update={
                "is_index": True,
                # Mounted at ``/index``, so that is its base URL too.
                "base_url": index_base_url(self.config),
                "index_base_url": index_base_url(self.config),
                "default_db": self._specs[0].name,
            }
        )
        index_links = [root_link(config.index_base_url, config.provider)] + [
            link_entry(
                id=spec.name,
                name=spec.title,
                description=spec.description,
                base_url=spec.base_url(self.config),
                homepage=spec.config(self.config).provider.homepage,
                link_type="child",
            )
            for spec in self._specs
        ]
        return build_optimade_app(
            config,
            title="OPTIMADE API - index meta-database",
            description="Index meta-database of the NOMAD OPTIMADE gateway, "
            "linking to the OPTIMADE databases it serves: "
            + ", ".join(f"`{spec.name}`" for spec in self._specs)
            + ".",
            entry_collections={
                "links": InMemoryCollection(
                    LinksResource, LinksMapper(config), config, index_links
                ),
                # Never served by the index, but optimade's `get_entries`
                # resolves the default `include=references` against the app's
                # collections.
                "references": InMemoryCollection(
                    ReferenceResource, ReferenceMapper(config), config
                ),
            },
            routers=[index_info.router, links.router],
            landing_collections=["links"],
        )

    async def _serve_index(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.index(scope, receive, send)

    @staticmethod
    def _redirect_to_index() -> RedirectResponse:
        # Relative, so it stays correct behind a proxy that adds a path prefix.
        return RedirectResponse(f"{INDEX_PATH}/")
