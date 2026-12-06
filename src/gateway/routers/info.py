"""``/info`` and ``/info/{entry}`` of a database, listing only the entry types
it serves.

optimade's own info router advertises every type in its global
``ENTRY_INFO_SCHEMAS`` (``structures``, ``references`` and ``files``), whatever
the app serves. `create_router` takes the served entry types, and everything
else the responses report, as arguments: the routes read nothing from
``request.app.state``. So e.g. ``files`` is neither listed nor has an
``/info/files``.
"""

from typing import Any

from fastapi import APIRouter, Request
from fastapi.exceptions import StarletteHTTPException
from optimade import __api_version__
from optimade.models import (
    EntryInfoResource,
    EntryInfoResponse,
    Implementation,
    InfoResponse,
    Provider,
)
from optimade.models.baseinfo import BaseInfoAttributes, BaseInfoResource, Link
from optimade.server.schemas import (
    ENTRY_INFO_SCHEMAS,
    ERROR_RESPONSES,
    retrieve_queryable_properties,
)

from gateway.routers.meta import response_meta

__all__ = ("create_router",)


def create_router(
    *,
    base_url: str,
    entry_types: list[str],
    license: str | None,
    config: Any,
    provider: Provider,
    implementation: Implementation,
    schema: str,
) -> APIRouter:
    """A router serving the ``/info`` of a database at `base_url` that serves
    `entry_types` (each must have an info schema), under the data `license`
    (a URL; an ``https://spdx.org/licenses/<id>`` one also lists ``<id>`` in
    ``available_licenses``). `config` is what optimade reads the described
    provider-specific properties from (``provider_fields``)."""
    unknown = set(entry_types) - set(ENTRY_INFO_SCHEMAS)
    if unknown:
        raise ValueError(f"No info schema for entry types {sorted(unknown)}.")

    major = __api_version__.split(".")[0]
    router = APIRouter(redirect_slashes=True)

    def meta(request: Request):
        return response_meta(
            request.url,
            provider=provider,
            implementation=implementation,
            schema=schema,
            data_returned=1,
            data_available=1,
        )

    @router.get(
        "/info",
        response_model=InfoResponse,
        response_model_exclude_unset=True,
        tags=["Info"],
        responses=ERROR_RESPONSES,
    )
    def get_info(request: Request) -> InfoResponse:
        return InfoResponse(
            meta=meta(request),
            data=BaseInfoResource(
                id=BaseInfoResource.model_fields["id"].default,
                type=BaseInfoResource.model_fields["type"].default,
                attributes=BaseInfoAttributes(
                    api_version=__api_version__,
                    available_api_versions=[
                        {
                            "url": f"{base_url.rstrip('/')}/v{major}",
                            "version": __api_version__,
                        }
                    ],
                    formats=["json"],
                    available_endpoints=["info", "links", *entry_types],
                    entry_types_by_format={"json": entry_types},
                    is_index=False,
                    license=Link(href=license) if license else None,
                    available_licenses=[license.split("/")[-1]]
                    if license and "https://spdx.org" in license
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
        if entry not in entry_types:
            raise StarletteHTTPException(
                status_code=404,
                detail=(
                    f"Entry info not found for {entry}, valid entry info "
                    f"endpoints are: {', '.join(entry_types)}"
                ),
            )
        entry_schema = ENTRY_INFO_SCHEMAS[entry]
        properties = retrieve_queryable_properties(
            entry_schema,
            {"id", "type", "attributes"},
            entry_type=entry,
            config=config,
        )
        output_fields_by_format = {"json": list(properties)}
        return EntryInfoResponse(
            meta=meta(request),
            data=EntryInfoResource(
                id=entry,
                formats=list(output_fields_by_format),
                description=getattr(entry_schema, "__doc__", "Entry Resources"),
                properties=properties,
                output_fields_by_format=output_fields_by_format,
            ),
        )

    return router
