"""ASGI entrypoint for the NOMAD OPTIMADE gateway.

Run with e.g. ``fastapi run`` (uses ``[tool.fastapi] entrypoint``) or
``uvicorn app.main:app``. All settings are below; none are read from the
environment.

The gateway mounts one FastAPI app per registered database, each built by a
`NomadApp` subclass in its own module under ``app/apps/``, plus the index
linking to them::

    /calculations/... NOMAD calculations         (docs: /calculations/v1/extensions/docs)
    /mofs/...         metal-organic frameworks   (docs: /mofs/v1/extensions/docs)
    /...              index meta-database

To add a database: create ``app/apps/<name>.py`` with a `NomadApp` subclass and
register it below.
"""

from optimade.models import Provider

from app.apps import calculations, mofs
from gateway.gateway import OptimadeGateway

gateway = OptimadeGateway(
    debug=False,
    base_url="http://localhost:5000",
    # The NOMAD API every database queries.
    nomad_api_url="https://nomad-lab.eu/backend/api/v1",
    # The index's provider; each database's ``provider`` overrides some of its fields.
    provider=Provider(
        prefix="nomad",
        name="Index meta-database of the NOMAD OPTIMADE gateway",
        description="NOMAD (Novel Materials Discovery) Laboratory data "
        "repository for computational materials science",
        homepage="https://nomad-lab.eu",
    ),
)
# The first is the index's default database.
gateway.register(calculations.CalculationsApp())
gateway.register(mofs.MofsApp())

app = gateway.build()
