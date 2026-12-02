"""ASGI entrypoint for the NOMAD OPTIMADE gateway.

Run with e.g. ``fastapi run`` (uses ``[tool.fastapi] entrypoint``) or
``uvicorn app.main:app``. Configuration is read from ``OPTIMADE_*`` environment
variables and the JSON/YAML file named by ``OPTIMADE_CONFIG_FILE``.

The gateway is a thin FastAPI app that mounts separate, self-contained FastAPI
apps, each defined in its own package under ``app/apps/``::

    /structures/...   all NOMAD structures       (docs: /structures/v1/extensions/docs)
    /mofs/...         metal-organic frameworks   (docs: /mofs/v1/extensions/docs)
    /...              index meta-database: info, links, versions (docs: /v1/extensions/docs)

To add a database: create ``app/apps/<name>/`` with a ``SPEC`` and an ``app``,
mount it below, and add its spec to ``DATABASES`` in ``app/apps/index``.
"""

from fastapi import FastAPI

from app.apps import index, mofs, structures
from app.config import CONFIG

# The container app has no routes or docs of its own: every request is served
# by one of the mounted apps.
app = FastAPI(
    root_path=CONFIG.root_path or "",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.mount("/structures", structures.app)
app.mount("/mofs", mofs.app)
# Mounted last: "/" matches every path, so it must come after the databases.
app.mount("/index", index.app)
