"""The gateway: collects the OPTIMADE databases to serve, then builds one
FastAPI app serving them plus the index meta-database that links to them.

    gateway = OptimadeGateway(base_url="https://example.org", provider={...})
    gateway.register(calculations.SPEC)   # served at /calculations
    gateway.register(mofs.SPEC)           # served at /mofs
    app = gateway.build()                 # the ASGI app; index at /index

`build` sees every registered database at once, so the index's links always
match what is mounted.
"""

from typing import Any, ClassVar

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from optimade import __api_version__
from optimade.models import Implementation, LinksResource, Provider
from optimade.models.links import LinksResourceAttributes
from optimade.server.routers import index_info
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field

from gateway import __version__
from gateway.apps import (
    OptimadeAppSpec,
    build_optimade_app,
    create_database_app,
)
from gateway.routers import links

__all__ = (
    "IMPLEMENTATION",
    "INDEX_PATH",
    "IndexConfig",
    "OptimadeGateway",
    "ServerConfig",
)

INDEX_PATH = "index"

IMPLEMENTATION = Implementation(
    name="OPTIMADE Translation Service for NOMAD",
    version=__version__,
    source_url="https://github.com/FAIRmat-NFDI/nomad-optimade-gateway",
    issue_tracker="https://github.com/FAIRmat-NFDI/nomad-optimade-gateway/issues",
    homepage="https://nomad-lab.eu",
    maintainer={"email": "support@nomad-lab.eu"},
)
"""This OPTIMADE implementation, reported by the index and every database (a
fixed `ServerConfig` attribute, not a setting)."""


# What optimade (routers, mappers, entry collections, exception handlers) and
# the NOMAD collection read from ``request.app.state.config``: the gateway
# builds one per mounted app (each database, and the index).


class ServerConfig(BaseModel):
    """One mounted app's config: the gateway's settings (see `OptimadeGateway`)
    plus, for a database, what its spec sets."""

    model_config = ConfigDict(extra="forbid")

    # Set by the gateway for each mounted app.

    base_url: str
    """This app's public URL."""
    index_base_url: str
    """The index's public URL."""
    provider: Provider
    debug: bool
    nomad_api_url: str
    nomad_api_token: str | None
    page_limit: int = 20
    page_limit_max: int = 500
    license: AnyHttpUrl | None = None
    default_db: str | None = None
    """The index's default database."""
    aliases: dict[str, dict[str, str]] = Field(default_factory=dict)
    length_aliases: dict[str, dict[str, str]] = Field(default_factory=dict)
    provider_fields: dict[str, list[str | dict[str, Any]]] = Field(default_factory=dict)

    # Fixed: read by optimade, never changed by the gateway.

    is_index: ClassVar[bool] = False
    implementation: ClassVar[Implementation] = IMPLEMENTATION
    schema_url: ClassVar[str] = (
        f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade.json"
    )
    index_schema_url: ClassVar[str] = (
        f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade_index.json"
    )
    validate_api_response: ClassVar[bool] = True
    request_delay: ClassVar[float | None] = None
    custom_landing_page: ClassVar[str | None] = None


class IndexConfig(ServerConfig):
    """The index meta-database's config: a `ServerConfig` that is the index."""

    is_index: ClassVar[bool] = True


class OptimadeGateway:
    """The databases the gateway serves, and the settings they share.

    `register` the databases, then `build` the FastAPI app: it mounts each
    database at ``/{spec.name}`` and the index meta-database linking to them at
    ``/index``; ``/`` redirects to the index. The app has no docs of its own:
    each mounted app has its own.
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
        """Public URL the gateway is served at; each database is at
        ``{base_url}/{name}`` and the index at ``{base_url}/index``. Every URL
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
            app.mount(
                f"/{spec.name}",
                create_database_app(
                    spec,
                    self._database_config(spec),
                    links=[self._root_link()],
                ),
            )
        return app

    def _url(self, path: str) -> str:
        """The public URL of `path` under the gateway."""
        return f"{self.base_url}/{path}"

    def _database_provider(self, spec: OptimadeAppSpec) -> Provider:
        """The gateway's provider with `spec`'s fields applied over it."""
        return Provider(
            **{**self.provider.model_dump(exclude_unset=True), **spec.provider}
        )

    def _database_config(self, spec: OptimadeAppSpec) -> ServerConfig:
        """What optimade reads for the database `spec`."""
        return ServerConfig(
            base_url=self._url(spec.name),
            index_base_url=self._url(INDEX_PATH),
            provider=self._database_provider(spec),
            debug=self.debug,
            nomad_api_url=self.nomad_api_url,
            nomad_api_token=self.nomad_api_token,
            page_limit=spec.page_limit,
            page_limit_max=spec.page_limit_max,
            license=AnyHttpUrl(spec.license) if spec.license else None,
            aliases={"structures": dict(spec.aliases)},
            length_aliases={"structures": dict(spec.length_aliases)},
            provider_fields={"structures": list(spec.provider_fields)},
        )

    def _root_link(self) -> LinksResource:
        """The ``root`` link to the index, named after the gateway's provider."""
        return LinksResource(
            id=INDEX_PATH,
            type="links",
            attributes=LinksResourceAttributes(
                name=self.provider.name,
                description="Index meta-database of the NOMAD OPTIMADE gateway",
                base_url=self._url(INDEX_PATH),
                homepage=self.provider.homepage,
                link_type="root",
            ),
        )

    def _create_index(self) -> FastAPI:
        """The index meta-database, linking to one child database per
        registered spec; the first is the default database."""
        config = IndexConfig(
            # Mounted at ``/index``, so that is its base URL too.
            base_url=self._url(INDEX_PATH),
            index_base_url=self._url(INDEX_PATH),
            provider=self.provider,
            debug=self.debug,
            nomad_api_url=self.nomad_api_url,
            nomad_api_token=self.nomad_api_token,
            default_db=self.specs[0].name,
        )
        index_links = [self._root_link()] + [
            LinksResource(
                id=spec.name,
                type="links",
                attributes=LinksResourceAttributes(
                    name=spec.title,
                    description=spec.description,
                    base_url=self._url(spec.name),
                    homepage=self._database_provider(spec).homepage,
                    link_type="child",
                ),
            )
            for spec in self.specs
        ]
        return build_optimade_app(
            config,
            title="OPTIMADE API - index meta-database",
            description="Index meta-database of the NOMAD OPTIMADE gateway, "
            "linking to the OPTIMADE databases it serves: "
            + ", ".join(f"`{spec.name}`" for spec in self.specs)
            + ".",
            # No entry collections: the links are fixed by the registered
            # databases and served by the static links router.
            entry_collections={},
            links=index_links,
            routers=[index_info.router, links.router],
            landing_endpoints=["links"],
        )
