"""`/info` and `/info/{entry}` listing only the entry types an app serves.

optimade's own info router advertises every type in its global
`ENTRY_INFO_SCHEMAS` (``structures``, ``references`` and ``files``), whatever
the app serves. Here the entry types are those of
``request.app.state.entry_collections`` that have an info schema, so e.g.
``files`` is neither listed nor has an ``/info/files``.
"""

from fastapi import APIRouter, Request
from fastapi.exceptions import StarletteHTTPException
from optimade import __api_version__
from optimade.models import EntryInfoResource, EntryInfoResponse, InfoResponse
from optimade.models.baseinfo import BaseInfoAttributes, BaseInfoResource, Link
from optimade.server.routers.utils import get_base_url, meta_values
from optimade.server.schemas import (
    ENTRY_INFO_SCHEMAS,
    ERROR_RESPONSES,
    retrieve_queryable_properties,
)

router = APIRouter(redirect_slashes=True)


def served_entry_types(request: Request) -> list[str]:
    """The entry types with an info schema that this app has a collection for."""
    return [
        name
        for name in request.app.state.entry_collections
        if name in ENTRY_INFO_SCHEMAS
    ]


@router.get(
    "/info",
    response_model=InfoResponse,
    response_model_exclude_unset=True,
    tags=["Info"],
    responses=ERROR_RESPONSES,
)
def get_info(request: Request) -> InfoResponse:
    config = request.app.state.config
    entry_types = served_entry_types(request)

    return InfoResponse(
        meta=meta_values(
            config,
            request.url,
            1,
            1,
            more_data_available=False,
            schema=config.schema_url,
        ),
        data=BaseInfoResource(
            id=BaseInfoResource.model_fields["id"].default,
            type=BaseInfoResource.model_fields["type"].default,
            attributes=BaseInfoAttributes(
                api_version=__api_version__,
                available_api_versions=[
                    {
                        "url": f"{get_base_url(config, request.url)}/v{__api_version__.split('.')[0]}",
                        "version": __api_version__,
                    }
                ],
                formats=["json"],
                available_endpoints=["info", "links", *entry_types],
                entry_types_by_format={"json": entry_types},
                is_index=False,
                license=Link(href=config.license) if config.license else None,
                available_licenses=[str(config.license).split("/")[-1]]
                if "https://spdx.org" in str(config.license)
                else None,
            ),
        ),
    )


@router.get(
    "/info/{entry}",
    response_model=EntryInfoResponse,
    response_model_exclude_unset=True,
    tags=["Info"],
    responses=ERROR_RESPONSES,
)
def get_entry_info(request: Request, entry: str) -> EntryInfoResponse:
    config = request.app.state.config
    entry_types = served_entry_types(request)
    if entry not in entry_types:
        raise StarletteHTTPException(
            status_code=404,
            detail=(
                f"Entry info not found for {entry}, valid entry info endpoints "
                f"are: {', '.join(entry_types)}"
            ),
        )

    schema = ENTRY_INFO_SCHEMAS[entry]
    properties = retrieve_queryable_properties(
        schema, {"id", "type", "attributes"}, entry_type=entry, config=config
    )
    output_fields_by_format = {"json": list(properties)}

    return EntryInfoResponse(
        meta=meta_values(
            config,
            request.url,
            1,
            1,
            more_data_available=False,
            schema=config.schema_url,
        ),
        data=EntryInfoResource(
            id=entry,
            formats=list(output_fields_by_format),
            description=getattr(schema, "__doc__", "Entry Resources"),
            properties=properties,
            output_fields_by_format=output_fields_by_format,
        ),
    )
