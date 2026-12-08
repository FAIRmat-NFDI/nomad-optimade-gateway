"""ASGI entrypoint for the NOMAD OPTIMADE gateway.

Run with e.g. ``fastapi run`` (uses ``[tool.fastapi] entrypoint``) or
``uvicorn app.main:app``. All settings are below; only those that differ per
deployment are read from the environment:

``GATEWAY_BASE_URL``
    The public URL the gateway is served at, without a trailing slash
    (default ``http://localhost:5000``, for ``fastapi dev --port 5000``).
``NOMAD_API_TOKEN``
    Optional bearer token for the NOMAD API.

The gateway mounts one FastAPI app per registered database, each built by a
`NomadApp` instance (``app``) in its own module under ``app/apps/``, plus the index
linking to them::

    /...                  index meta-database
    /app/calculations/... NOMAD calculations         (docs: /app/calculations/docs)
    /app/mofs/...         metal-organic frameworks   (docs: /app/mofs/docs)

To add a database: create ``app/apps/<name>.py`` with a `NomadApp` instance,
``app``, and register it below.
"""

import os

from optimade.models import Provider

from app.apps import calculations, mofs
from gateway.index import IndexApp
from gateway.main import OptimadeGateway

gateway = OptimadeGateway(
    base_url=os.environ.get("GATEWAY_BASE_URL", "http://localhost:5000"),
    # The NOMAD API every database queries.
    nomad_api_url="https://nomad-lab.eu/backend/api/v1",
    nomad_api_token=os.environ.get("NOMAD_API_TOKEN"),
    # The index meta-database; each database has its own provider.
    index=IndexApp(
        provider=Provider(
            prefix="nomad",
            name="Index meta-database of the NOMAD OPTIMADE gateway",
            description="NOMAD (Novel Materials Discovery) Laboratory data "
            "repository for computational materials science",
            homepage="https://nomad-lab.eu",
        ),
    ),
)

gateway.register(calculations.app)
gateway.register(mofs.app)

app = gateway.build()
