"""The index meta-database: the gateway's root, linking to its databases.

`IndexApp` builds the index's FastAPI app (landing page, ``/info``, ``/links``,
``/versions``). It belongs to a `gateway.main.OptimadeGateway`, from which it
reads its URL and the registered apps it links to; the gateway mounts each
app's own FastAPI app into the index's.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, FastAPI, Request
from optimade import __api_version__
from optimade.models import (
    IndexInfoAttributes,
    IndexInfoResource,
    IndexInfoResponse,
    LinksResource,
    LinksResponse,
    Provider,
)
from optimade.models.links import LinksResourceAttributes
from optimade.server.routers import versions
from optimade.server.routers.utils import JSONAPIResponse
from optimade.server.schemas import ERROR_RESPONSES

from gateway import VERSIONED
from gateway.base import OptimadeApp
from gateway.routers import landing

if TYPE_CHECKING:
    from gateway.main import OptimadeGateway

__all__ = ("IndexApp",)


@dataclass(kw_only=True, eq=False)
class IndexApp(OptimadeApp):
    """The index meta-database, served at the gateway's root.

    An `OptimadeApp`, like `gateway.nomad.NomadApp`: subclass it to
    override methods. It belongs to one gateway, which sets `gateway` when it
    is created; the index reads its URL and apps from it.
    """

    provider: Provider
    """The index's provider; each database has its own."""

    # ---- Set by the gateway ----

    gateway: OptimadeGateway = field(init=False, repr=False)
    """The gateway the index belongs to (set by `OptimadeGateway`)."""

    @property
    def base_url(self) -> str:
        """Public URL the index is served at: the gateway's."""
        return self.gateway.base_url

    @property
    def schema_url(self) -> str:
        """The index's schema URL: its own OpenAPI document."""
        return f"{self.base_url}/openapi.json"

    # ---- Links ----

    @staticmethod
    def link(
        id: str, provider: Provider, base_url: str, link_type: str
    ) -> LinksResource:
        """A link with `id` to the database at `base_url`, named after its
        `provider`."""
        return LinksResource(
            id=id,
            type="links",
            attributes=LinksResourceAttributes(
                name=provider.name,
                description=provider.description,
                base_url=base_url,
                homepage=provider.homepage,
                link_type=link_type,
            ),
        )

    @property
    def root_link(self) -> LinksResource:
        """The ``root`` link to the index: the index serves it, and so does
        every database, to link back."""
        return self.link("index", self.provider, self.base_url, "root")

    def child_links(self) -> list[LinksResource]:
        """One ``child`` link per app registered with the gateway, in
        registration order."""
        return [
            self.link(
                app.name,
                app.provider,
                self.base_url + self.gateway.app_path(app),
                "child",
            )
            for app in self.gateway.apps.values()
        ]

    # ---- Routers ----

    def info_router(self) -> APIRouter:
        """The index's ``/info`` (adapted from optimade's ``index_info``
        router, reading nothing from ``app.state``)."""
        router = APIRouter()

        @router.get(
            "/info",
            response_model=IndexInfoResponse,
            response_model_exclude_unset=True,
            tags=["Info"],
            responses=ERROR_RESPONSES,
        )
        def get_info(request: Request) -> IndexInfoResponse:
            return IndexInfoResponse(
                meta=self.meta(request.url, data_returned=1, data_available=1),
                data=IndexInfoResource(
                    id="/",
                    type="info",
                    attributes=IndexInfoAttributes(
                        api_version=__api_version__,
                        available_api_versions=[
                            {
                                "url": f"{self.base_url}{VERSIONED}/",
                                "version": __api_version__,
                            }
                        ],
                        formats=["json"],
                        available_endpoints=["info", "links"],
                        entry_types_by_format={"json": []},
                        is_index=True,
                    ),
                    # No ``default`` database (optional in the specification).
                    relationships=None,
                ),
            )

        return router

    def links_router(self) -> APIRouter:
        """The index's ``/links``: its `root_link`, then the `child_links` to
        the gateway's apps. They are fixed at start-up, so query parameters
        such as ``filter`` are not supported: clients get the whole (short)
        list."""
        links = [self.root_link, *self.child_links()]
        router = APIRouter()

        @router.get(
            "/links",
            response_model=LinksResponse,
            response_model_exclude_unset=True,
            tags=["Links"],
            responses=ERROR_RESPONSES,
        )
        def get_links(request: Request, filter: str | None = None) -> dict[str, Any]:
            # Only ``filter`` is read: answered with 501 rather than ignored.
            if filter:
                raise NotImplementedError(
                    "Filtering is not supported on the links endpoint."
                )
            return {
                "links": None,
                "data": links,
                "meta": self.meta(
                    request.url,
                    data_returned=len(links),
                    data_available=len(links),
                ),
                "included": [],
            }

        return router

    # ---- App ----

    def create_app(self) -> FastAPI:
        """The index's app, served at `base_url`, linking to the gateway's
        registered apps."""

        # Every route is under the gateway's base_path (the path of base_url),
        # so a proxy forwards requests unchanged; the gateway mounts the
        # databases under it too.
        prefix = self.gateway.base_path
        app = FastAPI(
            title=self.provider.name,
            description=self.provider.description,
            version=__api_version__,
            docs_url=None,
            redoc_url=None,
            openapi_url=f"{prefix}/openapi.json",
            default_response_class=JSONAPIResponse,
        )

        self.add_exception_handlers(app)

        endpoints = {
            "links": self.links_router(),
            "info": self.info_router(),
        }

        # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
        for router in endpoints.values():
            app.include_router(router, prefix=prefix)
            app.include_router(
                router, prefix=prefix + VERSIONED, include_in_schema=False
            )

        app.include_router(
            landing.create_router(
                provider=self.provider,
                implementation=self.implementation,
                base_url=self.base_url,
                endpoints=list(endpoints),
            ),
            prefix=prefix,
        )

        app.include_router(versions.router, prefix=prefix)

        return app
