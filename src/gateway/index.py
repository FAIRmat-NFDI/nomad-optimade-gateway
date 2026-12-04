"""The index meta-database app: links to the gateway's databases.

Its links (``root`` plus one ``child`` per registered database) are fixed at
start-up and served by the gateway's static links router, so it has no entry
collections.
"""

from typing import TYPE_CHECKING

from fastapi import FastAPI
from optimade.models import LinksResource
from optimade.server.exception_handlers import OPTIMADE_EXCEPTIONS
from optimade.server.routers import index_info, versions
from optimade.server.routers.utils import JSONAPIResponse

from gateway.apps import VERSIONED
from gateway.routers import landing
from gateway.routers import links as links_router

if TYPE_CHECKING:  # gateway.gateway imports this module
    from gateway.gateway import ServerConfig

__all__ = ("create_index",)


def create_index(
    config: "ServerConfig", links: list[LinksResource], databases: list[str]
) -> FastAPI:
    """The index meta-database app, with the `config` the gateway built for it
    and the `links` its ``/links`` serves (``root`` plus one ``child`` per
    database); `databases` names them in its description."""
    app = FastAPI(
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        default_response_class=JSONAPIResponse,
    )

    # Everything the routers (and exception handlers) read from
    # ``request.app.state``. No entry collections: every response is built from
    # the config and the fixed links.
    app.state.config = config
    app.state.links = links
    app.state.landing_endpoints = ["links"]

    for exception, handler in OPTIMADE_EXCEPTIONS:
        app.add_exception_handler(exception, handler)

    # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
    app.include_router(landing.router)
    app.include_router(versions.router)
    app.include_router(index_info.router)
    app.include_router(links_router.router)

    app.include_router(index_info.router, prefix=VERSIONED, include_in_schema=False)
    app.include_router(links_router.router, prefix=VERSIONED, include_in_schema=False)

    return app
