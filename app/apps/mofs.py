"""Metal-Organic Frameworks: NOMAD entries with a topology labelled `MOF`,
exposed as OPTIMADE `structures`."""

from app.apps.calculations import ALIASES as CALCULATION_ALIASES
from gateway.apps import NomadApp

#: Starts from the calculations mapping; override entries here where the
#: MOF data keeps a quantity somewhere else in NOMAD.
ALIASES = {
    **CALCULATION_ALIASES,
}


class MofsApp(NomadApp):
    """Metal-Organic Frameworks in NOMAD, served as OPTIMADE structures.

    Override `NomadApp`'s methods here to customise more, e.g.
    `create_structures_collection` to serve MOFs from another collection.
    """

    name = "mofs"
    provider = {
        "prefix": "nomad_mofs",
        "name": "NOMAD Metal-Organic Frameworks",
        "description": "Metal-Organic Frameworks in the NOMAD Repository and "
        "Archive, entries with a topology labelled MOF.",
        "homepage": "https://nomad-lab.eu/apps/mofs",
    }
    page_limit = 10
    page_limit_max = 10000
    aliases = ALIASES
    length_aliases = {
        "cartesian_site_positions": "nsites",
        "species_at_sites": "nsites",
    }
    provider_fields = ["upload_id", "upload_create_time"]
    # Entries with a topology labelled as a metal-organic framework.
    filter_locked = {"results.material.topology.label": "MOF"}
