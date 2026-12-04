"""``/``: the HTML landing page of an OPTIMADE app (a database or the index).

Adapted from optimade's ``optimade.server.routers.landing``. Reads the app's
``state.config``; the endpoints it lists are the app's own routes (see
`served_endpoints`), so they always match what is mounted.
"""

from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse
from optimade import __api_version__

TEMPLATE = (Path(__file__).parent / "static" / "landing_page.html").read_text()
"""The page, with ``{{ name }}``, ``{% ENDPOINTS %}`` and ``{% INDEX_BASE_URL %}``
placeholders."""

router = APIRouter(redirect_slashes=True)


def served_endpoints(app: FastAPI) -> list[str]:
    """The endpoint names `app` serves, e.g. ``links`` or ``structures``, in
    the order they were included and with ``info`` last.

    Taken from the app's OpenAPI schema (FastAPI caches it), which lists every
    documented route once, unversioned: routes with path parameters
    (``/structures/{entry_id}``, ``/info/{entry}``) and ``/versions`` are left
    out, as on optimade's own landing page.
    """
    names = [
        path.removeprefix("/")
        for path in app.openapi()["paths"]
        if "{" not in path and path != "/versions"
    ]
    return [name for name in names if name != "info"] + ["info"] * ("info" in names)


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

    endpoints = served_endpoints(request.app)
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
