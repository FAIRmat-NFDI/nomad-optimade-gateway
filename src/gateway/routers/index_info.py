"""``/info`` of the index meta-database.

Adapted from optimade's ``optimade.server.routers.index_info``. `create_router`
takes everything the response reports as arguments: the route reads nothing
from ``request.app.state``.
"""

from fastapi import APIRouter, Request
from optimade import __api_version__
from optimade.models import (
    Implementation,
    IndexInfoAttributes,
    IndexInfoResource,
    IndexInfoResponse,
    IndexRelationship,
    Provider,
    RelatedLinksResource,
)
from optimade.server.schemas import ERROR_RESPONSES

from gateway.routers.meta import response_meta

__all__ = ("create_router",)


def create_router(
    *,
    base_url: str,
    default_db: str,
    provider: Provider,
    implementation: Implementation,
    schema: str,
) -> APIRouter:
    """A router serving the index's ``/info``: served at `base_url`, with
    `default_db` (a ``child`` link's id) as its default database."""
    major = __api_version__.split(".")[0]
    router = APIRouter(redirect_slashes=True)

    @router.get(
        "/info",
        response_model=IndexInfoResponse,
        response_model_exclude_unset=True,
        tags=["Info"],
        responses=ERROR_RESPONSES,
    )
    def get_info(request: Request) -> IndexInfoResponse:
        return IndexInfoResponse(
            meta=response_meta(
                request.url,
                provider=provider,
                implementation=implementation,
                schema=schema,
                data_returned=1,
                data_available=1,
            ),
            data=IndexInfoResource(
                id=IndexInfoResource.model_fields["id"].default,
                type=IndexInfoResource.model_fields["type"].default,
                attributes=IndexInfoAttributes(
                    api_version=__api_version__,
                    available_api_versions=[
                        {
                            "url": f"{base_url.rstrip('/')}/v{major}/",
                            "version": __api_version__,
                        }
                    ],
                    formats=["json"],
                    available_endpoints=["info", "links"],
                    entry_types_by_format={"json": []},
                    is_index=True,
                ),
                relationships={
                    "default": IndexRelationship(
                        data={
                            "type": RelatedLinksResource.model_fields["type"].default,
                            "id": default_db,
                        }
                    )
                },
            ),
        )

    return router
