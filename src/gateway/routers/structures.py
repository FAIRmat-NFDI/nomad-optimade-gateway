"""``/structures`` and ``/structures/{entry_id}``, backed by a NOMAD collection.

Adapted from optimade's ``optimade.server.routers.structures`` and its
``get_entries`` / ``get_single_entry`` helpers, which read the app's
``request.app.state`` (config, entry collections, resource mapper).
`create_router` takes the adapter that runs the queries (a
`StructuresAdapter`), and what the responses report, as arguments instead.
"""

import urllib.parse
from collections.abc import Callable
from typing import Annotated, Any, Protocol

from fastapi import APIRouter, Depends, Request
from optimade.exceptions import InternalServerError, NotImplementedResponse
from optimade.models import (
    ResponseMeta,
    StructureResponseMany,
    StructureResponseOne,
    ToplevelLinks,
)
from optimade.server.query_params import EntryListingQueryParams, SingleEntryQueryParams
from optimade.server.schemas import ERROR_RESPONSES

__all__ = ("StructuresAdapter", "create_router")


class StructuresAdapter(Protocol):
    """Where the structures come from, e.g. a `gateway.nomad.NomadAdapter`."""

    def find(
        self,
        request: Request,
        params: EntryListingQueryParams | SingleEntryQueryParams,
    ) -> tuple[Any, int | None, bool, list[Any]]:
        """Run the request's query: the results (one resource or None for a
        single entry, else a list, with only the requested fields), the number
        returned, whether more are available, and the ``included``
        resources."""
        ...

    def count(self) -> int:
        """How many structures there are in all (``meta.data_available``)."""
        ...

    def next_page_params(
        self, params: EntryListingQueryParams, results: list[Any]
    ) -> dict[str, list[str]]:
        """The query parameters that select the page after `results`."""
        ...


def create_router(
    *,
    adapter: StructuresAdapter,
    base_url: str,
    meta: Callable[..., ResponseMeta],
) -> APIRouter:
    """A router serving the structures of `adapter`, for a database at
    `base_url` (its scheme and host start the ``next`` page links)."""
    parsed = urllib.parse.urlparse(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"

    router = APIRouter()

    @router.get(
        "/structures",
        response_model=StructureResponseMany,
        response_model_exclude_unset=True,
        tags=["Structures"],
        responses=ERROR_RESPONSES,
    )
    def get_structures(
        request: Request, params: Annotated[EntryListingQueryParams, Depends()]
    ) -> dict[str, Any]:
        results, data_returned, more, included = adapter.find(request, params)

        next_url = None
        if more:
            query = urllib.parse.parse_qs(request.url.query)
            query.update(adapter.next_page_params(params, results))
            next_url = (
                f"{origin}{request.url.path}?"
                f"{urllib.parse.urlencode(query, doseq=True)}"
            )

        return {
            "links": ToplevelLinks(next=next_url),
            "data": results or [],
            "meta": meta(
                request.url,
                data_returned=data_returned,
                data_available=adapter.count(),
                more_data_available=more,
            ),
            "included": included,
        }

    @router.get(
        "/structures/{entry_id:path}",
        response_model=StructureResponseOne,
        response_model_exclude_unset=True,
        tags=["Structures"],
        responses=ERROR_RESPONSES,
    )
    def get_single_structure(
        request: Request,
        entry_id: str,
        params: Annotated[SingleEntryQueryParams, Depends()],
    ) -> dict[str, Any]:
        # OPTIMADE v1.3: single-entry endpoints handle it or answer 501.
        if "dimension_slices" in request.query_params:
            raise NotImplementedResponse(
                detail="Slices of list properties (`dimension_slices`) are not "
                "implemented."
            )
        params.filter = f'id="{entry_id}"'  # type: ignore[attr-defined]
        results, data_returned, more, included = adapter.find(request, params)
        if more:
            raise InternalServerError(
                detail="more_data_available MUST be False for single entry "
                f"response, however it is {more}",
            )

        return {
            "links": ToplevelLinks(next=None),
            "data": results or None,
            "meta": meta(
                request.url,
                data_returned=data_returned,
                data_available=adapter.count(),
                more_data_available=more,
            ),
            "included": included,
        }

    return router
