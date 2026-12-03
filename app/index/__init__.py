"""Index meta-database: links to the OPTIMADE databases the gateway serves.

The database apps themselves are built in their own packages under
``app/apps/`` and mounted next to the index in ``app/main.py``.
"""

from optimade.models import LinksResource, ReferenceResource
from optimade.server.mappers import LinksMapper, ReferenceMapper
from optimade.server.mappers.entries import BaseResourceMapper
from optimade.server.routers import index_info, landing, links, versions

from app.apps import mofs, structures
from app.apps.base import include_versioned, link_entry, new_app, root_link
from app.config import CONFIG
from app.server.entry_collections.in_memory import InMemoryCollection

#: The databases the index links to, the first being the default one. Each
#: must also be mounted under ``/{spec.name}`` in ``app/main.py``.
DATABASES = [structures.SPEC, mofs.SPEC]

config = CONFIG.model_copy(
    update={
        "is_index": True,
        "index_base_url": CONFIG.base_url or CONFIG.index_base_url,
        "default_db": DATABASES[0].name,
    }
)

app = new_app(
    config,
    title="OPTIMADE API - index meta-database",
    description="Index meta-database of the NOMAD OPTIMADE gateway, linking "
    "to the OPTIMADE databases it serves: "
    + ", ".join(f"`{spec.name}`" for spec in DATABASES)
    + ".",
)

index_links = [root_link(config)] + [
    link_entry(
        id=spec.name,
        name=spec.title,
        description=spec.description,
        base_url=spec.base_url(CONFIG),
        homepage=config.provider.homepage,
        link_type="child",
    )
    for spec in DATABASES
]

app.state.entry_collections = {
    "links": InMemoryCollection(
        LinksResource, LinksMapper(config), config, index_links
    ),
    # Never served by the index, but optimade's `get_entries` resolves the
    # default `include=references` against the app's collections.
    "references": InMemoryCollection(
        ReferenceResource, ReferenceMapper(config), config
    ),
}
app.state.base_resource_mapper = BaseResourceMapper(config)

app.include_router(landing.router)
app.include_router(versions.router)
include_versioned(app, index_info.router, links.router)
