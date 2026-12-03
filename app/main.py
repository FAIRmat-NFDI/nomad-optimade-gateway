"""ASGI entrypoint for the NOMAD OPTIMADE gateway.

Run with e.g. ``fastapi run`` (uses ``[tool.fastapi] entrypoint``) or
``uvicorn app.main:app``. The settings below are defaults: ``OPTIMADE_*``
environment variables (e.g. ``OPTIMADE_BASE_URL``) override them.

The gateway mounts one FastAPI app per registered database, each described by
a ``SPEC`` in its own package under ``app/apps/``, plus the index linking to
them::

    /calculations/... NOMAD calculations         (docs: /calculations/v1/extensions/docs)
    /mofs/...         metal-organic frameworks   (docs: /mofs/v1/extensions/docs)
    /index/...        index meta-database        (docs: /index/v1/extensions/docs)

To add a database: create ``app/apps/<name>/`` with a ``SPEC`` and register it
below.
"""

from app.apps import calculations, mofs
from gateway.config import ServerConfig
from gateway.gateway import OptimadeGateway

CONFIG = ServerConfig(
    debug=False,
    nomad_base_url="https://nomad-lab.eu/backend/api/v1",
    base_url="http://localhost:5000",
    index_base_url="http://localhost:5000",
    page_limit=10,
    page_limit_max=10000,
    # The index's provider; each database's SPEC overrides some of its fields.
    provider={
        "prefix": "nomad",
        "name": "NOMAD Repository and Archive",
        "description": "NOMAD (Novel Materials Discovery) Laboratory data "
        "repository for computational materials science",
        "homepage": "https://nomad-lab.eu",
    },
)

gateway = OptimadeGateway(CONFIG)
gateway.register(calculations.SPEC)  # the first is the index's default database
gateway.register(mofs.SPEC)

app = gateway.build()
