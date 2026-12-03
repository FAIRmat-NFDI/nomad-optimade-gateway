"""ASGI entrypoint for the NOMAD OPTIMADE gateway.

Run with e.g. ``fastapi run`` (uses ``[tool.fastapi] entrypoint``) or
``uvicorn gateway.main:app``. Configuration is read from ``OPTIMADE_*`` environment
variables and the JSON/YAML file named by ``OPTIMADE_CONFIG_FILE``.

The gateway mounts one FastAPI app per registered database, each described by
a ``SPEC`` in its own package under ``gateway/apps/``, plus the index linking to
them::

    /calculations/... NOMAD calculations         (docs: /calculations/v1/extensions/docs)
    /mofs/...         metal-organic frameworks   (docs: /mofs/v1/extensions/docs)
    /index/...        index meta-database        (docs: /index/v1/extensions/docs)

To add a database: create ``gateway/apps/<name>/`` with a ``SPEC`` and register it
below.
"""

from gateway.apps import calculations, mofs
from gateway.config import CONFIG
from gateway.gateway import OptimadeGateway

app = OptimadeGateway(CONFIG)
app.register(calculations.SPEC)  # the first is the index's default database
app.register(mofs.SPEC)
