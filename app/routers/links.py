from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from optimade.models import LinksResponse
from optimade.server.config import ServerConfig
from optimade.server.query_params import EntryListingQueryParams
from optimade.server.routers.utils import get_entries
from optimade.server.schemas import ERROR_RESPONSES
from optimade.server.routers.utils import meta_values


router = APIRouter(redirect_slashes=True)

CONFIG = ServerConfig(schema_url="https://schemas.optimade.org/openapi/v1/optimade.json")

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

    return {
        "links": None,
        "data": [],
        "meta": meta_values(
            config=CONFIG,
            url=request.url,
            data_returned=0,
            data_available=0,
            more_data_available=False,
            schema="https://schemas.optimade.org/openapi/v1/optimade.json"
        ),
        "included": [],
    }
