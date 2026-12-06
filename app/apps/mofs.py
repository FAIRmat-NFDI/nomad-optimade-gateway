"""Metal-Organic Frameworks: NOMAD entries with a topology labelled `MOF`,
exposed as OPTIMADE `structures`."""

from app.apps.calculations import ALIASES as CALCULATION_ALIASES
from app.apps.calculations import PROVIDER_FIELDS
from gateway.apps import OptimadeAppSpec

#: Starts from the calculations mapping; override entries here where the
#: MOF data keeps a quantity somewhere else in NOMAD.
ALIASES = {
    **CALCULATION_ALIASES,
}

SPEC = OptimadeAppSpec(
    name="mofs",
    title="NOMAD Metal-Organic Frameworks",
    description="Metal-Organic Frameworks in NOMAD (entries with a topology "
    "labelled MOF), served as OPTIMADE structures.",
    provider={
        "prefix": "nomad_mofs",
        "name": "NOMAD Metal-Organic Frameworks",
        "description": "Metal-Organic Frameworks in the NOMAD Repository and "
        "Archive, entries with a topology labelled MOF.",
        "homepage": "https://nomad-lab.eu/apps/mofs",
    },
    page_limit=10,
    page_limit_max=10000,
    aliases=ALIASES,
    length_aliases={
        "cartesian_site_positions": "nsites",
        "species_at_sites": "nsites",
    },
    provider_fields=PROVIDER_FIELDS,
    # Entries with a topology labelled as a metal-organic framework.
    filter_locked={"results.material.topology.label": "MOF"},
)
