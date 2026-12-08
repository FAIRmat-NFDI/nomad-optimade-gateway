"""The gateway: collects the OPTIMADE databases to serve, then links them
together with the index meta-database (`gateway.index.IndexApp`) in one
FastAPI app.

    gateway = OptimadeGateway(
        index=IndexApp(provider=Provider(...)),
        base_url="https://example.org",
    )
    gateway.register(NomadApp(name="calculations", ...))  # at /app/calculations
    gateway.register(NomadApp(name="mofs", ...))          # at /app/mofs
    app = gateway.build()  # the ASGI app: the index, at /

A database is anything with a `name`, a `provider` and a
``create_app(gateway)`` method that builds its FastAPI app from what the
gateway knows (where it is served, the link back to the index, the NOMAD API
all databases share): see `App`. `gateway.nomad.NomadApp` is the one for
NOMAD databases.

`build` sees every registered database at once, so the index's links always
match what is mounted: it builds the index app, mounts each database's app in
it and gives each the ``root`` link back to the index.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit

from fastapi import FastAPI
from optimade.models import Provider

from gateway.index import IndexApp


class App(Protocol):
    """A database the gateway serves, e.g. a `gateway.nomad.NomadApp`."""

    name: str
    """URL path segment and links `id`, e.g. ``"mofs"`` ->
    ``/app/mofs/v1/...``."""

    provider: Provider
    """The database's provider, reported in its responses' ``meta``; its name,
    description and homepage are also those of the index's link to it."""

    def create_app(self, gateway: OptimadeGateway) -> FastAPI:
        """The app, for `gateway` to mount at ``gateway.app_path(self)``. It
        takes what it needs from the gateway: where it is served
        (``gateway.base_url + gateway.app_path(self)``), the ``root`` link
        back to the index (``gateway.index.root_link``) and shared settings
        such as the NOMAD API."""
        ...


@dataclass(kw_only=True)
class OptimadeGateway:
    """The databases the gateway serves, and the settings they share.

    `register` the databases, then `build` the FastAPI app: the `index`,
    served at the path of `base_url` (``/`` when it has none), with each
    database mounted in it at ``/app/{name}``.
    """

    index: IndexApp
    """The index meta-database, served at `base_url`."""

    base_url: str
    """Public URL the gateway, and so its index, is served at; each database is
    at ``{base_url}/app/{name}``. Every URL the gateway advertises (links,
    ``available_api_versions``) is built from it, so it must be the address
    clients use. The gateway is also served at its path: with
    ``https://example.org/optimade`` it answers at ``/optimade/...``, so a
    proxy in front of it forwards requests unchanged (no prefix stripping, no
    ``--root-path``). Give it without a trailing slash: it is not checked."""

    nomad_api_url: str = "https://nomad-lab.eu/backend/api/v1"
    """Base URL of the NOMAD API every database queries, by default the public
    NOMAD's. A local NOMAD is usually at e.g.
    ``http://localhost:8000/nomad-oasis/api/v1`` (NOMAD's default
    ``api_base_path`` is ``/nomad-oasis``)."""

    nomad_api_token: str | None = None
    """Optional bearer token for the NOMAD API."""

    apps: dict[str, App] = field(default_factory=dict, init=False)
    """The registered database apps by name, in registration order (see
    `register`)."""

    def __post_init__(self) -> None:
        # The index belongs to this gateway: it reads its URL and apps from it.
        self.index.gateway = self

    def register(self, app: App) -> None:
        """Serve `app` at ``app_path(app)`` and link it from the index."""
        if app.name in self.apps:
            raise ValueError(f"A database cannot be named {app.name!r}: taken.")

        self.apps[app.name] = app

    def app_path(self, app: App) -> str:
        """The path `app` is mounted at: ``/app/{name}``, apart from the
        index's own paths, so any name is free."""
        return f"/app/{app.name}"

    @property
    def base_path(self) -> str:
        """The path of `base_url`, e.g. ``"/optimade"``, or ``""`` when the
        gateway is served at the root of its host."""
        return urlsplit(self.base_url).path.rstrip("/")

    def build(self) -> FastAPI:
        """The FastAPI app: the index, with each registered database's app
        mounted in it at ``app_path(app)``; the index links to each, and each
        links back to the index. All of it is served at `base_path`."""
        index = self.index.create_app()
        for app in self.apps.values():
            index.mount(self.app_path(app), app.create_app(self))

        if not self.base_path:
            return index

        # Serve the index under the path of base_url. Mount sets root_path for
        # the index and the databases, so their docs and openapi.json URLs
        # include the prefix too.
        root = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        root.mount(self.base_path, index)
        return root
