"""NOMAD calculations: entries with a simulation program name, exposed as
OPTIMADE `structures` and `trajectories`."""

from optimade.models import Provider

from gateway.nomad import (
    NomadAdapter,
    NomadApp,
    NomadFilters,
    NomadTrajectoryAdapter,
    NomadTrajectoryFilters,
)

#: OPTIMADE field -> NOMAD search quantity.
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

#: OPTIMADE field -> NOMAD search quantity, for trajectories. The frames are
#: the systems an entry stores. NOMAD does not index their number: the number
#: of calculations is the closest quantity, and not smaller.
TRAJECTORY_ALIASES = {
    "id": "entry_id",
    "last_modified": "last_processing_time",
    "nframes": "results.properties.n_calculations",
}

#: Entries served as trajectories: those with a structure and with two or more
#: calculations.
TRAJECTORY_FILTER = {
    "and": [
        {"optimade.nsites": {"gte": 1}},
        {"results.properties.n_calculations": {"gte": 2}},
    ]
}

#: Entries that have a `results.method.simulation.program_name` quantity.
FILTER_LOCKED = {"quantities": "results.method.simulation.program_name"}

app = NomadApp(
    name="calculations",
    provider=Provider(
        prefix="nomad",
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
            filter_locked=FILTER_LOCKED,
        ),
    ),
    trajectories=NomadTrajectoryAdapter(
        page_limit=10,
        page_limit_max=100,
        filters=NomadTrajectoryFilters(
            aliases=TRAJECTORY_ALIASES,
            filter_locked={"and": [FILTER_LOCKED, TRAJECTORY_FILTER]},
        ),
    ),
)
"""NOMAD calculations, served as OPTIMADE structures and trajectories."""
