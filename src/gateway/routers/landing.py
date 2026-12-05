"""``/``: the HTML landing page of a database app or of the index meta-database.

Adapted from optimade's ``optimade.server.routers.landing``. `create_router`
takes everything the page shows as arguments, so the route reads nothing from
the request or ``request.app.state``; the page is rendered once, when the
router is created.
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from optimade import __api_version__
from optimade.models import Implementation, Provider

from gateway import VERSIONED

__all__ = ("create_router",)

TEMPLATE = (Path(__file__).parent / "static" / "landing_page.html").read_text()
"""The page, with ``{{ name }}``, ``{% ENDPOINTS %}`` and ``{% INDEX_BASE_URL %}``
placeholders."""


def render(
    *,
    provider: Provider,
    implementation: Implementation,
    base_url: str,
    index_base_url: str,
    endpoints: list[str],
) -> str:
    """The landing page HTML, linking `endpoints` under ``{base_url}/vMAJOR/``."""
    versioned_url = f"{base_url.rstrip('/')}{VERSIONED}/"

    html = TEMPLATE
    for name, value in {
        "api_version": __api_version__,
        "provider.name": provider.name,
        "provider.prefix": provider.prefix,
        "provider.description": provider.description,
        "provider.homepage": str(provider.homepage or ""),
        "implementation.name": implementation.name or "",
        "implementation.version": implementation.version or "",
        "implementation.source_url": str(implementation.source_url or ""),
    }.items():
        html = html.replace(f"{{{{ {name} }}}}", value)

    html = html.replace(
        "{% ENDPOINTS %}",
        "\n".join(
            f'<li><a href="{versioned_url}{e}">{versioned_url}{e}</a></li>'
            for e in endpoints
        ),
    )
    return html.replace(
        "{% INDEX_BASE_URL %}",
        f'<h3>Index base URL:</h3>\n<p><a href="{index_base_url}">'
        f"{index_base_url}</a></p>\n",
    )


def create_router(
    *,
    provider: Provider,
    implementation: Implementation,
    base_url: str,
    index_base_url: str,
    endpoints: list[str],
) -> APIRouter:
    """A router serving, at ``/``, the landing page for these values (see
    `render`)."""
    html = render(
        provider=provider,
        implementation=implementation,
        base_url=base_url,
        index_base_url=index_base_url,
        endpoints=endpoints,
    )

    router = APIRouter(redirect_slashes=True)

    @router.get("/", response_class=HTMLResponse, include_in_schema=False)
    def landing() -> HTMLResponse:
        """Show the landing page when the base URL is accessed."""
        return HTMLResponse(html)

    return router
