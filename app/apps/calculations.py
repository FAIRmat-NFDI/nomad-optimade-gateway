"""NOMAD calculations: entries with a simulation program name, exposed as
OPTIMADE `structures`."""

from gateway.apps import OptimadeAppSpec, ProviderProperty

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

#: What NOMAD stores in an enumeration where it has determined nothing.
NOT_DETERMINED = ("unavailable", "not processed")

#: NOMAD search quantities served under the database's prefix.
PROVIDER_FIELDS = [
    ProviderProperty(
        name="upload_id",
        nomad_path="upload_id",
        type="string",
        description="The persistent and globally unique identifier of the "
        "NOMAD upload the entry belongs to.",
        sortable=True,
    ),
    ProviderProperty(
        name="upload_create_time",
        nomad_path="upload_create_time",
        type="timestamp",
        description="The date and time when the upload was created in NOMAD.",
        sortable=True,
    ),
    ProviderProperty(
        name="program_name",
        nomad_path="results.method.simulation.program_name",
        type="string",
        description="The name of the simulation program that produced the entry.",
        sortable=True,
    ),
    ProviderProperty(
        name="program_version",
        nomad_path="results.method.simulation.program_version",
        type="string",
        description="The version of the simulation program.",
        sortable=True,
    ),
    ProviderProperty(
        name="method_name",
        nomad_path="results.method.method_name",
        type="string",
        description="The common name of the method used, e.g. DFT, GW, BSE, "
        "DMFT or TB.",
        unknown_values=NOT_DETERMINED,
    ),
    ProviderProperty(
        name="xc_functional_type",
        nomad_path="results.method.simulation.dft.xc_functional_type",
        type="string",
        description="The class of the exchange-correlation functional of a "
        "DFT calculation in line with Jacob's ladder, e.g. LDA, GGA, meta-GGA "
        "or hybrid.",
        unknown_values=NOT_DETERMINED,
    ),
    ProviderProperty(
        name="basis_set_type",
        nomad_path="results.method.simulation.dft.basis_set_type",
        type="string",
        description="The basis set functions used, e.g. plane waves, "
        "gaussians, numeric AOs or (L)APW+lo.",
        unknown_values=NOT_DETERMINED,
    ),
    ProviderProperty(
        name="core_electron_treatment",
        nomad_path="results.method.simulation.dft.core_electron_treatment",
        type="string",
        description="How the core electrons are described: full all "
        "electron, all electron frozen core or pseudopotential.",
        unknown_values=NOT_DETERMINED,
    ),
    ProviderProperty(
        name="xc_functional_names",
        nomad_path="results.method.simulation.dft.xc_functional_names",
        type="list",
        description="The libxc names of the exchange-correlation functionals "
        "of a DFT calculation.",
    ),
    ProviderProperty(
        name="spin_polarized",
        nomad_path="results.method.simulation.dft.spin_polarized",
        type="boolean",
        description="Whether the DFT calculation is spin-polarized. Set for "
        "a minority of entries only: null means that it is not recorded, not "
        "that the calculation is unpolarized.",
    ),
    ProviderProperty(
        name="cell_volume",
        nomad_path="results.properties.structures.structure_original.cell_volume",
        type="float",
        description="The volume of the cell of the structure as it was "
        "calculated, in cubic angstrom.",
        unit="angstrom^3",
        si_factor=1e-30,
        sortable=True,
    ),
    ProviderProperty(
        name="band_gap",
        nomad_path="results.properties.electronic.band_gap.value",
        type="list",
        description="The electronic band gaps of the entry in eV, one item "
        "per band-gap record. An entry holds one record per spin channel of "
        "each calculation it combines; `band_gap_spin_channel` gives the "
        "spin channel of each item, in the same order. A value of 0 is a "
        "vanishing band gap; null means that no band gap was determined.",
        unit="eV",
        si_factor=1.602176634e-19,
        records="results.properties.electronic.band_gap",
    ),
    ProviderProperty(
        name="band_gap_spin_channel",
        nomad_path="results.properties.electronic.band_gap.index",
        type="list",
        description="The spin channel (0 or 1) of each item of `band_gap`, "
        "in the same order.",
        records="results.properties.electronic.band_gap",
    ),
]

SPEC = OptimadeAppSpec(
    name="calculations",
    title="NOMAD calculations",
    description="NOMAD calculations (entries with a simulation program name), "
    "served as OPTIMADE structures.",
    provider={
        "prefix": "nomad_calculations",
        "name": "NOMAD calculations",
        "description": "Calculations in the NOMAD Repository and Archive, "
        "entries with a simulation program name.",
        "homepage": "https://nomad-lab.eu/apps/calculations",
    },
    page_limit=10,
    page_limit_max=10000,
    aliases=ALIASES,
    length_aliases={
        "cartesian_site_positions": "nsites",
        "species_at_sites": "nsites",
    },
    provider_fields=PROVIDER_FIELDS,
    # Entries that have a `results.method.simulation.program_name` quantity.
    filter_locked={"quantities": "results.method.simulation.program_name"},
)
