"""`/links` served from a fixed list of `LinksResource`s in `app.state.links`.

The gateway's links are known at start-up (the index's `child` databases and
each database's `root` link back to the index), so they are not fetched from
NOMAD.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from optimade.models import LinksResponse
from optimade.server.query_params import EntryListingQueryParams
from optimade.server.routers.utils import meta_values
from optimade.server.schemas import ERROR_RESPONSES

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
        raise NotImplementedError("Filtering is not supported on the links endpoint.")

    config = request.app.state.config
    data = list(getattr(request.app.state, "links", []))

    return {
        "links": None,
        "data": data,
        "meta": meta_values(
            config=config,
            url=request.url,
            data_returned=len(data),
            data_available=len(data),
            more_data_available=False,
        ),
        "included": [],
    }
