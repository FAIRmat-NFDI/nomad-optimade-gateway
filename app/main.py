"""ASGI entrypoint for the NOMAD OPTIMADE gateway.

Run with e.g. ``fastapi run`` (uses ``[tool.fastapi] entrypoint``) or
``uvicorn app.main:app``. Configuration is read from ``OPTIMADE_*`` environment
variables and the JSON/YAML file named by ``OPTIMADE_CONFIG_FILE``.

The gateway is a thin FastAPI app that mounts separate, self-contained FastAPI
apps, each defined in its own package under ``app/apps/``::

    /calculations/... NOMAD calculations         (docs: /calculations/v1/extensions/docs)
    /mofs/...         metal-organic frameworks   (docs: /mofs/v1/extensions/docs)
    /index/...        index meta-database        (docs: /index/v1/extensions/docs)

To add a database: create ``app/apps/<name>/`` with a ``SPEC`` and an ``app``,
mount it below, and add its spec to ``DATABASES`` in ``app/apps/index``.
"""

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app import index
from app.apps import calculations, mofs
from app.config import CONFIG

# The container app has no docs of its own and only one route, redirecting
# ``/`` to the index meta-database: every other request is served by one of the
# mounted apps.
app = FastAPI(
    root_path=CONFIG.root_path or "",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    # Relative, so it stays correct behind a proxy that adds a path prefix.
    return RedirectResponse("index/")


app.mount("/index", index.app)
app.mount("/calculations", calculations.app)
app.mount("/mofs", mofs.app)
