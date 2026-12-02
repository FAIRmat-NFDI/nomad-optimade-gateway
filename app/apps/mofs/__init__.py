"""Metal-organic frameworks: NOMAD entries with a topology labelled `MOF`,
exposed as OPTIMADE `structures`."""

from app.apps.base import OptimadeAppSpec, create_database_app
from app.apps.structures import ALIASES as STRUCTURE_ALIASES
from app.config import CONFIG

#: Starts from the generic structure mapping; override entries here where the
#: MOF data keeps a quantity somewhere else in NOMAD.
ALIASES = {
    **STRUCTURE_ALIASES,
}

SPEC = OptimadeAppSpec(
    name="mofs",
    title="NOMAD metal-organic frameworks",
    description="Metal-organic frameworks in NOMAD (entries with a topology "
    "labelled MOF), served as OPTIMADE structures.",
    aliases=ALIASES,
    length_aliases={
        "cartesian_site_positions": "nsites",
        "species_at_sites": "nsites",
    },
    provider_fields=["upload_id", "upload_create_time"],
    # Entries with a topology labelled as a metal-organic framework.
    filter_locked={"results.material.topology.label": "MOF"},
)

app = create_database_app(SPEC, CONFIG)
