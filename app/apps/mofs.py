"""Metal-Organic Frameworks: NOMAD entries with a topology labelled `MOF`,
exposed as OPTIMADE `structures`.

To customise more than the settings, subclass `NomadApp` here, override e.g.
``filter_field`` (filter mapping), ``to_structure`` (structure mapping) or
``find`` (querying), and create ``app`` from the subclass.
"""

from optimade.models import Provider

from app.apps.calculations import ALIASES as CALCULATION_ALIASES
from gateway.nomadapp import NomadApp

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
    page_limit=10,
    page_limit_max=10000,
    aliases=ALIASES,
    provider_fields=["upload_id", "upload_create_time"],
    # Entries with a topology labelled as a metal-organic framework.
    filter_locked={"results.material.topology.label": "MOF"},
)
"""Metal-Organic Frameworks in NOMAD, served as OPTIMADE structures."""
