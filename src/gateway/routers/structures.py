"""``/structures`` and ``/structures/{entry_id}``, backed by a NOMAD collection.

Adapted from optimade's ``optimade.server.routers.structures`` and its
``get_entries`` / ``get_single_entry`` helpers, which read the app's
``request.app.state`` (config, entry collections, resource mapper).
`create_router` takes the collection, and what the responses report, as
arguments instead.
"""

import urllib.parse
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from optimade.exceptions import InternalServerError, NotImplementedResponse
from optimade.models import (
    Implementation,
    Provider,
    StructureResponseMany,
    StructureResponseOne,
    ToplevelLinks,
)
from optimade.server.entry_collections import EntryCollection
from optimade.server.query_params import EntryListingQueryParams, SingleEntryQueryParams
from optimade.server.routers.utils import (
    get_included_relationships,
    handle_response_fields,
)
from optimade.server.schemas import ERROR_RESPONSES

from gateway.routers.meta import response_meta

__all__ = ("create_router",)


def create_router(
    *,
    collection: EntryCollection,
    base_url: str,
    provider: Provider,
    implementation: Implementation,
    schema: str,
) -> APIRouter:
    """A router serving the structures of `collection`, for a database at
    `base_url` (its scheme and host start the ``next`` page links)."""
    parsed = urllib.parse.urlparse(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"

    # The relationship types ``include`` may name (optimade's default is
    # ``include=references``). Never queried: structures carry no
    # relationships, as NOMAD offers no OPTIMADE references.
    relationship_types: dict[str, Any] = {
        "references": None,
        "structures": collection,
    }

    router = APIRouter(redirect_slashes=True)

    def find(
        request: Request, params: EntryListingQueryParams | SingleEntryQueryParams
    ) -> tuple[Any, int | None, bool, list[Any]]:
        """Run the query; the results (with only the requested fields), the
        number returned, whether more are available, and the ``included``."""
        params.check_params(request.query_params, collection.resource_mapper)
        results, data_returned, more_data_available, fields, include_fields = (
            collection.find(params)
        )
        include = params.include.split(",") if getattr(params, "include", "") else []
        included = (
            get_included_relationships(results, relationship_types, include)
            if results is not None
            else []
        )
        if results is not None and (fields or include_fields):
            results = handle_response_fields(results, fields, include_fields)
        return results, data_returned, more_data_available, included

    def meta(request: Request, data_returned: int | None, more: bool):
        return response_meta(
            request.url,
            provider=provider,
            implementation=implementation,
            schema=schema,
            data_returned=data_returned,
            data_available=len(collection),
            more_data_available=more,
        )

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
        results, data_returned, more, included = find(request, params)

        next_url = None
        if more:
            query = urllib.parse.parse_qs(request.url.query)
            query.update(collection.get_next_query_params(params, results))
            next_url = (
                f"{origin}{request.url.path}?"
                f"{urllib.parse.urlencode(query, doseq=True)}"
            )

        return {
            "links": ToplevelLinks(next=next_url),
            "data": results or [],
            "meta": meta(request, data_returned, more),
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
        if "dimension_slices" in request.query_params:
            raise NotImplementedResponse(
                detail="Slices of list properties (`dimension_slices`) are not "
                "implemented."
            )
        params.filter = f'id="{entry_id}"'  # type: ignore[attr-defined]
        results, data_returned, more, included = find(request, params)
        if more:
            raise InternalServerError(
                detail="more_data_available MUST be False for single entry "
                f"response, however it is {more}",
            )
        # One entry at most: a list only if response fields were selected.
        if isinstance(results, list):
            results = results[0] if results else None

        return {
            "links": ToplevelLinks(next=None),
            "data": results or None,
            "meta": meta(request, data_returned, more),
            "included": included,
        }

    return router
