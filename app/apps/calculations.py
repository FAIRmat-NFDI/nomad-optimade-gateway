"""NOMAD calculations: entries with a simulation program name, exposed as
OPTIMADE `structures`."""

from optimade.models import Provider

from gateway.nomad import NomadAdapter, NomadApp, NomadFilters

#: OPTIMADE field name -> NOMAD search quantity.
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
    "nperiodic_dimensions": "results.properties.structures.structure_original.nperiodic_dimensions",
    "nsites": "results.properties.structures.structure_original.n_sites",
}

app = NomadApp(
    name="calculations",
    provider=Provider(
        prefix="nomad_calculations",
        name="NOMAD calculations",
        description="Calculations in the NOMAD Repository and Archive, "
        "entries with a simulation program name.",
        homepage="https://nomad-lab.eu/apps/calculations",
    ),
    adapter=NomadAdapter(
        page_limit=10,
        page_limit_max=100,
        filters=NomadFilters(
            aliases=ALIASES,
            provider_fields=["upload_id", "upload_create_time"],
            # Entries that have a `results.method.simulation.program_name` quantity.
            filter_locked={"quantities": "results.method.simulation.program_name"},
        ),
    ),
)
"""NOMAD calculations, served as OPTIMADE structures."""
