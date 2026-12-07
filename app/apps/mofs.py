"""Metal-Organic Frameworks: NOMAD entries with a topology labelled `MOF`,
exposed as OPTIMADE `structures`.

To customise more than the settings, subclass the part that does it here,
e.g. `NomadFilters` (``filter_field``: filter mapping) or `NomadAdapter`
(``to_structure``: structure mapping; ``find``: querying), and create ``app``
with the subclass.
"""

from optimade.models import Provider

from app.apps.calculations import ALIASES as CALCULATION_ALIASES
from gateway.nomad import NomadAdapter, NomadApp, NomadFilters

#: Starts from the calculations mapping; override entries here where the
#: MOF data keeps a quantity somewhere else in NOMAD.
ALIASES = {
    **CALCULATION_ALIASES,
}

app = NomadApp(
    name="mofs",
    provider=Provider(
        prefix="nomad_mofs",
        name="NOMAD Metal-Organic Frameworks",
        description="Metal-Organic Frameworks in the NOMAD Repository and "
        "Archive, entries with a topology labelled MOF.",
        homepage="https://nomad-lab.eu/apps/mofs",
    ),
    adapter=NomadAdapter(
        page_limit=10,
        page_limit_max=10000,
        filters=NomadFilters(
            aliases=ALIASES,
            provider_fields=["upload_id", "upload_create_time"],
            # Entries with a topology labelled as a metal-organic framework.
            filter_locked={"results.material.topology.label": "MOF"},
        ),
    ),
)
"""Metal-Organic Frameworks in NOMAD, served as OPTIMADE structures."""
