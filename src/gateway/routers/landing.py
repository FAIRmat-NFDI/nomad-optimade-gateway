"""``/``: the HTML landing page of an OPTIMADE app (a database or the index).

Adapted from optimade's ``optimade.server.routers.landing``. Reads the app's
``state.config`` and ``state.landing_endpoints`` (the endpoint names to list,
``info`` is always added).
"""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from optimade import __api_version__

TEMPLATE = (Path(__file__).parent / "static" / "landing_page.html").read_text()
"""The page, with ``{{ name }}``, ``{% ENDPOINTS %}`` and ``{% INDEX_BASE_URL %}``
placeholders."""

router = APIRouter(redirect_slashes=True)


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
def landing(request: Request) -> HTMLResponse:
    """Show the landing page when the base URL is accessed."""
    config = request.app.state.config
    provider = config.provider
    implementation = config.implementation
    versioned_url = f"{config.base_url.rstrip('/')}/v{__api_version__.split('.')[0]}/"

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

    endpoints = [*request.app.state.landing_endpoints, "info"]
    html = html.replace(
        "{% ENDPOINTS %}",
        "\n".join(
            f'<li><a href="{versioned_url}{e}">{versioned_url}{e}</a></li>'
            for e in endpoints
        ),
    )
    html = html.replace(
        "{% INDEX_BASE_URL %}",
        f'<h3>Index base URL:</h3>\n<p><a href="{config.index_base_url}">'
        f"{config.index_base_url}</a></p>\n",
    )
    return HTMLResponse(html)
