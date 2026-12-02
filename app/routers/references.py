from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from optimade.models import (
    ReferenceResponseMany,
    ReferenceResponseOne,
)
from optimade.server.config import ServerConfig
from optimade.server.query_params import EntryListingQueryParams, SingleEntryQueryParams
from optimade.server.routers.utils import get_entries, get_single_entry
from optimade.server.schemas import ERROR_RESPONSES
from optimade.server.routers.utils import meta_values

router = APIRouter(redirect_slashes=True)

CONFIG = ServerConfig()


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
    return {
        "links": None,
        "data": [],
        "meta": meta_values(
            config=CONFIG,
            url=request.url,
            data_returned=0,
            data_available=0,
            more_data_available=False,
            schema=CONFIG.schema_url
            if not CONFIG.is_index
            else CONFIG.index_schema_url,
        ),
        "included": [],
    }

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
    return {
        "links": None,
        "data": None,
        "meta": meta_values(
            config=CONFIG,
            url=request.url,
            data_returned=0,
            data_available=0,
            more_data_available=False,
            schema=CONFIG.schema_url,
        ),
        "included": [],
    }