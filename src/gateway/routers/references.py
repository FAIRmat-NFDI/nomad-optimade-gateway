"""``/references``, always empty: NOMAD offers no OPTIMADE references, so there
is no collection behind it. Query parameters are accepted but ignored.

`create_router` takes what the response ``meta`` reports as arguments: the
routes read nothing from ``request.app.state``.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from optimade.models import (
    Implementation,
    Provider,
    ReferenceResponseMany,
    ReferenceResponseOne,
)
from optimade.server.query_params import EntryListingQueryParams, SingleEntryQueryParams
from optimade.server.schemas import ERROR_RESPONSES

from gateway.routers.meta import response_meta

__all__ = ("create_router",)


def create_router(
    *, provider: Provider, implementation: Implementation, schema: str
) -> APIRouter:
    """A router serving the (empty) ``/references`` and
    ``/references/{entry_id}``, with `provider`, `implementation` and `schema`
    in the response ``meta``."""
    router = APIRouter(redirect_slashes=True)

    def empty(request: Request, data: list | None) -> dict[str, Any]:
        return {
            "links": None,
            "data": data,
            "meta": response_meta(
                request.url,
                provider=provider,
                implementation=implementation,
                schema=schema,
                data_returned=0,
                data_available=0,
            ),
            "included": [],
        }

    @router.get(
        "/references",
        response_model=ReferenceResponseMany,
        response_model_exclude_unset=True,
        tags=["References"],
        responses=ERROR_RESPONSES,
    )
    def get_references(
        request: Request, params: Annotated[EntryListingQueryParams, Depends()]
    ) -> dict[str, Any]:
        return empty(request, [])

    @router.get(
        "/references/{entry_id:path}",
        response_model=ReferenceResponseOne,
        response_model_exclude_unset=True,
        tags=["References"],
        responses=ERROR_RESPONSES,
    )
    def get_single_reference(
        request: Request,
        entry_id: str,
        params: Annotated[SingleEntryQueryParams, Depends()],
    ) -> dict[str, Any]:
        return empty(request, None)

    return router
