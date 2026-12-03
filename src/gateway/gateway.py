"""The gateway: collects the OPTIMADE databases to serve, then builds one
FastAPI app serving them plus the index meta-database that links to them.

    gateway = OptimadeGateway(CONFIG)
    gateway.register(calculations.SPEC)   # served at /calculations
    gateway.register(mofs.SPEC)           # served at /mofs
    app = gateway.build()                 # the ASGI app; index at /index

`build` sees every registered database at once, so the index's links always
match what is mounted.
"""

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from optimade.models import LinksResource
from optimade.server.mappers import LinksMapper
from optimade.server.routers import index_info

from gateway.apps import (
    INDEX_PATH,
    OptimadeAppSpec,
    build_optimade_app,
    create_database_app,
    index_base_url,
    link_entry,
    root_link,
)
from gateway.config import IndexConfig, ServerConfig
from gateway.routers import links

__all__ = ("OptimadeGateway",)


class OptimadeGateway:
    """The databases the gateway serves, and the config they share.

    `register` the databases, then `build` the FastAPI app: it mounts each
    database at ``/{spec.name}`` and the index meta-database linking to them at
    ``/index``; ``/`` redirects to the index. The app has no docs of its own:
    each mounted app has its own.
    """

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self.specs: list[OptimadeAppSpec] = []
        """The registered databases, in registration order."""

    def register(self, spec: OptimadeAppSpec) -> None:
        """Serve the database `spec` at ``/{spec.name}`` and link it from the
        index. The first one registered is the index's default database."""
        if spec.name == INDEX_PATH or spec.name in {s.name for s in self.specs}:
            raise ValueError(f"A database cannot be named {spec.name!r}: taken.")
        self.specs.append(spec)

    def build(self) -> FastAPI:
        """The FastAPI app serving the registered databases and their index."""
        if not self.specs:
            raise ValueError("The gateway needs at least one database.")

        # Behind a proxy that strips a path prefix, run the server with
        # ``--root-path <prefix>``.
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @app.get("/", include_in_schema=False)
        def redirect_to_index() -> RedirectResponse:
            # Relative, so it stays correct behind a proxy that adds a path prefix.
            return RedirectResponse(f"{INDEX_PATH}/")

        app.mount(f"/{INDEX_PATH}", self._create_index())
        for spec in self.specs:
            app.mount(f"/{spec.name}", create_database_app(spec, self.config))
        return app

    def _create_index(self) -> FastAPI:
        """The index meta-database, linking to one child database per
        registered spec; the first is the default database."""
        config = IndexConfig(
            **{
                **dict(self.config),
                # Mounted at ``/index``, so that is its base URL too.
                "base_url": index_base_url(self.config),
                "index_base_url": index_base_url(self.config),
                "default_db": self.specs[0].name,
            }
        )
        flat_links = [root_link(config.index_base_url, config.provider)] + [
            link_entry(
                id=spec.name,
                name=spec.title,
                description=spec.description,
                base_url=spec.base_url(self.config),
                homepage=spec.config(self.config).provider.homepage,
                link_type="child",
            )
            for spec in self.specs
        ]
        mapper = LinksMapper(config)
        index = build_optimade_app(
            config,
            title="OPTIMADE API - index meta-database",
            description="Index meta-database of the NOMAD OPTIMADE gateway, "
            "linking to the OPTIMADE databases it serves: "
            + ", ".join(f"`{spec.name}`" for spec in self.specs)
            + ".",
            # The links are fixed by the registered databases: served as a list
            # (`app.state.links`) by the gateway's links router, not from a
            # collection.
            entry_collections={},
            routers=[index_info.router, links.router],
            landing_endpoints=["links"],
        )
        index.state.links = [
            LinksResource(**mapper.map_back(link)) for link in flat_links
        ]
        return index
