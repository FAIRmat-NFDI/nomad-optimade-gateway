"""``/trajectories`` and ``/trajectories/{entry_id}``, backed by a NOMAD
adapter.

As `gateway.routers.structures`, with the trajectory models, and with
``dimension_slices`` on a single trajectory.
"""

import urllib.parse
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from optimade.exceptions import InternalServerError
from optimade.models import ResponseMeta, ToplevelLinks
from optimade.server.query_params import EntryListingQueryParams, SingleEntryQueryParams
from optimade.server.schemas import ERROR_RESPONSES

from gateway.models import TrajectoryResponseMany, TrajectoryResponseOne
from gateway.routers.structures import StructuresAdapter

__all__ = ("create_router",)


def create_router(
    *,
    adapter: StructuresAdapter,
    base_url: str,
    meta: Callable[..., ResponseMeta],
) -> APIRouter:
    """A router serving the trajectories of `adapter`, for a database at
    `base_url` (its scheme and host start the ``next`` page links)."""
    parsed = urllib.parse.urlparse(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"

    router = APIRouter()

    @router.get(
        "/trajectories",
        response_model=TrajectoryResponseMany,
        response_model_exclude_unset=True,
        tags=["Trajectories"],
        responses=ERROR_RESPONSES,
    )
    def get_trajectories(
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
        "/trajectories/{entry_id:path}",
        response_model=TrajectoryResponseOne,
        response_model_exclude_unset=True,
        tags=["Trajectories"],
        responses=ERROR_RESPONSES,
    )
    def get_single_trajectory(
        request: Request,
        entry_id: str,
        params: Annotated[SingleEntryQueryParams, Depends()],
        dimension_slices: Annotated[
            str,
            Query(
                description="Slices of the list properties, by dimension name: a "
                "comma-separated list of `<dimension name>[<start>:<stop>:<step>]`"
                ", with 0-based indexes and an inclusive stop.\nExample: "
                "`dimension_slices=dim_frames[:99:10],dim_sites[30:70:]`",
            ),
        ] = "",
    ) -> dict[str, Any]:
        # The adapter reads both from the query parameters.
        params.dimension_slices = dimension_slices  # type: ignore[attr-defined]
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
