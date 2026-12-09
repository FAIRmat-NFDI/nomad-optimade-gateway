"""The app: a NOMAD database's OPTIMADE endpoints.

`NomadApp` is the `gateway.main.App` of a NOMAD database: it builds its
FastAPI app, with the landing page, ``/versions`` and the ``links``,
``references``, ``structures`` and ``info`` endpoints, and ``trajectories`` when
it has a trajectories adapter. Every router is created
by a factory with the values it reports, and the error responses come from
`gateway.base.OptimadeApp`: nothing is read from ``request.app.state``. Only
``structures`` and ``trajectories`` are backed by NOMAD (by the app's
`gateway.nomad.NomadAdapter`s);
``links`` (fixed at start-up; a ``filter`` gets 501) and ``references``
(always empty) are static.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import FastAPI
from optimade import __api_version__
from optimade.models import Provider
from optimade.server.routers import versions
from optimade.server.routers.utils import JSONAPIResponse
from pydantic import AnyHttpUrl

from gateway import VERSIONED
from gateway.base import OptimadeApp
from gateway.nomad.adapter import NomadAdapter
from gateway.routers import info, landing, links, references, structures, trajectories

if TYPE_CHECKING:
    from gateway.main import OptimadeGateway

__all__ = ("NAME_PATTERN", "NomadApp")

NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]*")
"""A database name: a single, lowercase URL path segment."""


@dataclass(kw_only=True, eq=False)
class NomadApp(OptimadeApp):
    """A NOMAD database, for `gateway.main.OptimadeGateway.register`: builds
    its OPTIMADE app, serving its ``/structures`` with its `adapter`.

    Create one per database with its settings (the fields below); subclass it
    to change the endpoints (`create_app`).
    """

    name: str
    """URL path segment and links `id`, e.g. ``"mofs"`` -> ``/app/mofs/v1/...``;
    lowercase letters, digits, ``_`` or ``-``."""

    provider: Provider
    """This database's provider, reported in every response's ``meta``. Its
    ``prefix`` names the provider-specific fields (``_<prefix>_...``)."""

    adapter: NomadAdapter
    """Serves the structures from NOMAD (with its field mapping and filter
    translation, ``adapter.filters``)."""

    trajectories: NomadAdapter | None = None
    """Serves the same entries as trajectories, with the systems each stores
    as frames (a `gateway.nomad.NomadTrajectoryAdapter`); without one, the
    database serves no trajectories."""

    license: str | None = None
    """URL of the license of the database's data, reported by its ``/info``;
    an ``https://spdx.org/licenses/<id>`` URL also lists ``<id>`` in
    ``available_licenses``."""

    def __post_init__(self) -> None:
        if not NAME_PATTERN.fullmatch(self.name):
            raise ValueError(
                f"A database name must be lowercase letters, digits, '_' or '-' "
                f"(it is a URL path segment), not {self.name!r}."
            )
        # The provider fields are named after the provider's prefix.
        self.adapter.filters.prefix = self.provider.prefix
        if self.trajectories:
            self.trajectories.filters.prefix = self.provider.prefix

    @property
    def schema_url(self) -> str:
        """The OPTIMADE schema every response's ``meta`` reports: the
        specification's, for the supported API version."""
        return f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade.json"

    def create_app(self, gateway: OptimadeGateway) -> FastAPI:
        """The database's OPTIMADE app, for `gateway` to mount at
        ``gateway.app_path(self)``: it links back to the index and queries the
        gateway's NOMAD API. Every router gets what it reports as arguments:
        the app has no ``app.state``."""
        base_url = gateway.base_url + gateway.app_path(self)
        self.adapter.connect(gateway.nomad_api_url, gateway.nomad_api_token)
        if self.trajectories:
            self.trajectories.connect(gateway.nomad_api_url, gateway.nomad_api_token)

        app = FastAPI(
            title=self.provider.name,
            description=self.provider.description,
            version=__api_version__,
            docs_url="/docs",
            openapi_url="/openapi.json",
            default_response_class=JSONAPIResponse,
            separate_input_output_schemas=False,
        )

        self.add_exception_handlers(app)

        endpoints = {
            "links": links.create_router(
                links=[gateway.index.root_link], meta=self.meta
            ),
            "references": references.create_router(meta=self.meta),
            "structures": structures.create_router(
                adapter=self.adapter, base_url=base_url, meta=self.meta
            ),
        }
        if self.trajectories:
            endpoints["trajectories"] = trajectories.create_router(
                adapter=self.trajectories, base_url=base_url, meta=self.meta
            )
        endpoints["info"] = info.create_router(
            base_url=base_url,
            entry_types=[name for name in endpoints if name != "links"],
            license=self.license,
            meta=self.meta,
        )

        app.include_router(versions.router)
        # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
        for router in endpoints.values():
            app.include_router(router)
            app.include_router(router, prefix=VERSIONED, include_in_schema=False)

        app.include_router(
            landing.create_router(
                provider=self.provider,
                implementation=self.implementation,
                base_url=base_url,
                endpoints=list(endpoints),
            )
        )

        return app
