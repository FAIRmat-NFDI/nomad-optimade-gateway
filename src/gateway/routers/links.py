"""``/links``: a fixed list of `LinksResource`s.

The gateway's links are known at start-up (the index's ``root`` and ``child``
links, each database's ``root`` link back to the index), so no entry collection
is needed. `create_router` takes them, and what the response ``meta`` reports,
as arguments: the route reads nothing from ``request.app.state``. Query
parameters such as ``filter`` are not supported: clients get the whole (short)
list.
"""

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Request
from optimade.models import LinksResource, LinksResponse, ResponseMeta
from optimade.server.schemas import ERROR_RESPONSES

__all__ = ("create_router",)


def create_router(
    *,
    links: list[LinksResource],
    meta: Callable[..., ResponseMeta],
) -> APIRouter:
    """A router serving `links` at ``/links``, whose responses' ``meta``
    `meta` builds."""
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
            "meta": meta(
                request.url,
                data_returned=len(links),
                data_available=len(links),
            ),
            "included": [],
        }

    return router
