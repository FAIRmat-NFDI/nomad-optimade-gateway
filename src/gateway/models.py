"""OPTIMADE entry types that `optimade-python-tools` has no model for yet."""

from typing import Annotated, Any, Literal

from optimade.models import EntryResource, EntryResourceAttributes
from optimade.models.responses import EntryResponseMany, EntryResponseOne
from optimade.models.structures import Species
from optimade.models.utils import OptimadeField, StrictField, SupportLevel

__all__ = (
    "TRAJECTORY_DIMENSIONS",
    "TrajectoryResource",
    "TrajectoryResourceAttributes",
    "TrajectoryResponseMany",
    "TrajectoryResponseOne",
)

#: The dimension names of the list properties of a trajectory, outermost
#: first, as the OPTIMADE property definitions declare them.
TRAJECTORY_DIMENSIONS: dict[str, tuple[str, ...]] = {
    "reference_frames": ("dim_trajectory_reference_frames",),
    "structure_features": ("dim_frames", "dim_features"),
    "lattice_vectors": ("dim_frames", "dim_lattice", "dim_spatial"),
    "cartesian_site_positions": ("dim_frames", "dim_sites", "dim_spatial"),
    "species_at_sites": ("dim_frames", "dim_sites"),
    "species": ("dim_frames", "dim_species"),
    "dimension_types": ("dim_frames", "dim_lattice"),
    "nperiodic_dimensions": ("dim_frames",),
    "nsites": ("dim_frames",),
}


def _per_frame(description: str) -> Any:
    """The field of a property with one item per frame. Such a property is
    read from the stored systems, so it cannot be filtered or sorted on."""
    return OptimadeField(
        description=f"{description} One item per frame (`dim_frames`); the item "
        "of a frame whose system lacks the value is `null`. Returned only when "
        "named in `response_fields`.",
        support=SupportLevel.OPTIONAL,
        queryable=SupportLevel.OPTIONAL,
        sortable=False,
    )


class TrajectoryResourceAttributes(EntryResourceAttributes):
    """The properties of a trajectory: an ordered sequence of structures."""

    nframes: Annotated[
        int | None,
        OptimadeField(
            description="The number of frames in the trajectory: the number of "
            "systems NOMAD stores for the entry. A filter or sort on it compares "
            "NOMAD's number of calculations instead, which is larger for entries "
            "that do not store a system for every calculation.",
            support=SupportLevel.MUST,
            queryable=SupportLevel.MUST,
            sortable=False,
        ),
    ] = None

    reference_frames: Annotated[
        list[int] | None,
        OptimadeField(
            description="The indexes of the frames that represent the "
            "trajectory. One index: the first frame for molecular dynamics (the "
            "starting configuration), the last frame otherwise (for a geometry "
            "optimisation, the relaxed structure). The structure with the same "
            "`id` holds this frame.",
            support=SupportLevel.OPTIONAL,
            queryable=SupportLevel.OPTIONAL,
            sortable=False,
        ),
    ] = None

    structure_features: Annotated[
        list[list[str]] | None,
        OptimadeField(
            description="The special features the frames use. None are used: "
            "one empty list, which stands for every frame.",
            support=SupportLevel.MUST,
            queryable=SupportLevel.OPTIONAL,
            sortable=False,
        ),
    ] = None

    lattice_vectors: Annotated[
        list[list[list[float | None]] | None] | None,
        _per_frame("The three lattice vectors in Cartesian coordinates, in angstrom."),
    ] = None

    cartesian_site_positions: Annotated[
        list[list[list[float]] | None] | None,
        _per_frame("The Cartesian position of each site, in angstrom."),
    ] = None

    species_at_sites: Annotated[
        list[list[str] | None] | None,
        _per_frame("The name of the species at each site."),
    ] = None

    species: Annotated[
        list[list[Species] | None] | None,
        _per_frame("The species of the sites: one per distinct site label."),
    ] = None

    dimension_types: Annotated[
        list[list[int] | None] | None,
        _per_frame(
            "Whether each lattice vector is a periodic direction (1) or not (0)."
        ),
    ] = None

    nperiodic_dimensions: Annotated[
        list[int | None] | None,
        _per_frame("The number of periodic directions."),
    ] = None

    nsites: Annotated[
        list[int | None] | None,
        _per_frame("The number of sites."),
    ] = None


class TrajectoryResource(EntryResource):
    """Representing a trajectory."""

    type: Annotated[
        Literal["trajectories"],
        StrictField(
            description="The name of the type of an entry: `trajectories`.",
            pattern="^trajectories$",
            support=SupportLevel.MUST,
            queryable=SupportLevel.MUST,
        ),
    ] = "trajectories"

    attributes: TrajectoryResourceAttributes


class TrajectoryResponseOne(EntryResponseOne):
    """The response to a request for one trajectory."""

    data: Annotated[
        TrajectoryResource | dict[str, Any] | None,
        StrictField(
            description="A single trajectories entry resource.",
            union_mode="left_to_right",
        ),
    ]


class TrajectoryResponseMany(EntryResponseMany):
    """The response to a request for a list of trajectories."""

    data: Annotated[
        list[TrajectoryResource] | list[dict[str, Any]],
        StrictField(
            description="List of unique OPTIMADE trajectories entry resource objects.",
            uniqueItems=True,
            union_mode="left_to_right",
        ),
    ]
