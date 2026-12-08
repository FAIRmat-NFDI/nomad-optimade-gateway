"""Metal-Organic Frameworks: NOMAD entries with a topology labelled `MOF`,
exposed as OPTIMADE `structures`.

To customise more than the settings, subclass the part that does it here,
e.g. `NomadFilters` (``filter_field``: filter mapping) or `NomadAdapter`
(``to_structure``: structure mapping; ``find``: querying), and create ``app``
with the subclass.
"""

from optimade.models import Provider

from app.apps.calculations import PROVIDER_FIELDS
from gateway.nomad import NomadAdapter, NomadApp, NomadFilters

#: Starts from the calculations mapping; override entries here where the
#: MOF data keeps a quantity somewhere else in NOMAD.
ALIASES = {
    "id": "entry_id",
    "last_modified": "last_processing_time",
    "elements_ratios": "results.material.elemental_composition.atomic_fraction",
    "chemical_formula_descriptive": "results.material.chemical_formula_descriptive",
    "chemical_formula_reduced": "results.material.chemical_formula_reduced",
    "chemical_formula_anonymous": "results.material.chemical_formula_anonymous",
    "chemical_formula_hill": "results.material.chemical_formula_hill",
    "elements": "results.material.elements",
    "nelements": "results.material.n_elements",
    "nperiodic_dimensions": "optimade.nperiodic_dimensions",
    "nsites": "optimade.nsites",
}

app = NomadApp(
    name="mofs",
    provider=Provider(
        prefix="nomad",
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
            provider_fields=PROVIDER_FIELDS,
            # Entries with a topology labelled as a metal-organic framework.
            filter_locked={"results.material.topology.label": "MOF"},
        ),
    ),
)
"""Metal-Organic Frameworks in NOMAD, served as OPTIMADE structures."""
