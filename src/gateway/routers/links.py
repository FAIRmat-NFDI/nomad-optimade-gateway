"""``/links``: a fixed list of `LinksResource`s.

The gateway's links are known at start-up (the index's ``root`` and ``child``
links, each database's ``root`` link back to the index), so no entry collection
is needed. `create_router` takes them, and what the response ``meta`` reports,
as arguments: the route reads nothing from ``request.app.state``. Query
parameters such as ``filter`` are not supported: clients get the whole (short)
list.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from optimade.models import Implementation, LinksResource, LinksResponse, Provider
from optimade.server.query_params import EntryListingQueryParams
from optimade.server.schemas import ERROR_RESPONSES

from gateway.routers.meta import response_meta

__all__ = ("create_router",)


def create_router(
    *,
    links: list[LinksResource],
    provider: Provider,
    implementation: Implementation,
    schema: str,
) -> APIRouter:
    """A router serving `links` at ``/links``, with `provider`, `implementation`
    and `schema` in the response ``meta``."""
    router = APIRouter(redirect_slashes=True)

    @router.get(
        "/links",
        response_model=LinksResponse,
        response_model_exclude_unset=True,
        tags=["Links"],
        responses=ERROR_RESPONSES,
    )
    def get_links(
        request: Request, params: Annotated[EntryListingQueryParams, Depends()]
    ) -> dict[str, Any]:
        if params.filter:
            raise NotImplementedError(
                "Filtering is not supported on the links endpoint."
            )
        return {
            "links": None,
            "data": links,
            "meta": response_meta(
                request.url,
                provider=provider,
                implementation=implementation,
                schema=schema,
                data_returned=len(links),
                data_available=len(links),
            ),
            "included": [],
        }

    return router
