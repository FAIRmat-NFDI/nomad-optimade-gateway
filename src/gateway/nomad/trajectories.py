"""NOMAD entries served as OPTIMADE trajectories: the systems an entry stores
(``run[0].system``) are the frames.

`NomadTrajectoryAdapter` is the adapter of a database's ``/trajectories``, with
`NomadTrajectoryFilters` as its field mapping. The per-frame properties are
read from the archive and returned only when the request names them in
``response_fields``; on a single trajectory they can be cut along any of their
dimensions with ``dimension_slices``.
"""

from dataclasses import dataclass
from typing import Any

from fastapi import Request
from optimade.exceptions import BadRequest, NotFound
from optimade.server.query_params import SingleEntryQueryParams

from gateway.models import TRAJECTORY_DIMENSIONS, TrajectoryResourceAttributes
from gateway.nomad.adapter import (
    _METER_TO_ANGSTROM,
    WORKFLOW_NAME,
    NomadAdapter,
    Params,
)
from gateway.nomad.filters import NomadFilters
from gateway.slices import Slice, parse_dimension_slices, take

__all__ = ("NomadTrajectoryAdapter", "NomadTrajectoryFilters")

NSITES = "optimade.nsites"
"""The search quantity with the number of sites, used to size a request."""

FRAME_SOURCES = {
    "lattice_vectors": "lattice_vectors",
    "cartesian_site_positions": "positions",
    "species_at_sites": "labels",
    "species": "labels",
    "nsites": "labels",
    "dimension_types": "periodic",
    "nperiodic_dimensions": "periodic",
}
"""The quantity of a system's atoms that each per-frame field is built from."""

_FIXED_LENGTHS = {"dim_lattice": 3, "dim_spatial": 3}
"""The lengths of the dimensions that are the same for every trajectory."""

_DIMENSIONS = {name for axes in TRAJECTORY_DIMENSIONS.values() for name in axes}


@dataclass(kw_only=True, eq=False)
class NomadTrajectoryFilters(NomadFilters):
    """The field mapping of trajectories: as `NomadFilters`, with the
    attributes of a trajectory instead of a structure's."""

    @property
    def attribute_fields(self) -> set[str]:
        """Every OPTIMADE attribute a trajectory has: the standard ones and
        the provider fields."""
        return set(TrajectoryResourceAttributes.model_fields) | {
            self.provider_field_name(quantity) for quantity in self.provider_fields
        }


@dataclass(kw_only=True, eq=False)
class NomadTrajectoryAdapter(NomadAdapter):
    """Serves a database's trajectories from NOMAD: its entries, with the
    systems each stores as frames. Its `filters` are a
    `NomadTrajectoryFilters`."""

    max_frame_values: int = 200_000
    """The largest number of values along the frames, summed over the entries
    of a response, that one request may ask for: sites times frames when a
    per-site property is requested, frames otherwise."""

    max_index_keys: int = 1000
    """The most systems of one entry asked for index by index; a longer
    stepped selection is read as one range and thinned out here."""

    # Every list property needs the number of frames, for its metadata.
    archive_fields: frozenset[str] = frozenset(
        {"nframes", "reference_frames", "structure_features", *FRAME_SOURCES}
    )

    def find(
        self, request: Request, params: Params
    ) -> tuple[Any, int | None, bool, list[Any]]:
        """Run the request's query, as `NomadAdapter.find` does, for
        trajectories: what only the archive holds is added by `add_frames`,
        cut as ``dimension_slices`` asks."""
        self.check_query_params(request, params)
        if getattr(params, "response_format", "json") != "json":
            raise BadRequest(
                detail=f"Response format {params.response_format} is not "
                "supported, please use response_format='json'"
            )
        self.check_include(params)
        single = isinstance(params, SingleEntryQueryParams)
        fields = self.requested_fields(params)
        slices = self.dimension_slices(params)
        limit, offset = self.page(request, params)

        include = self.filters.backend_fields(fields | {"id"})
        if fields & self.archive_fields:
            include += [WORKFLOW_NAME, NSITES]

        docs, total = self.search(
            self.filters.to_query(getattr(params, "filter", None)),
            limit=limit,
            offset=offset,
            sort=self.sort(params),
            include=include,
        )
        docs = [self.flatten(doc) for doc in docs]
        resources = [self.to_trajectory(doc) for doc in docs]
        if resources and fields & self.archive_fields:
            self.add_frames(resources, docs, fields, slices)
        for resource in resources:
            resource["meta"] = {
                "property_metadata": self.property_metadata(resource, fields, slices)
            }
        resources = [self.select_fields(r, fields) for r in resources]

        data_returned = total if total is not None else len(resources)
        if single:
            if data_returned > 1:
                raise NotFound(
                    detail=f"Instead of a single entry, {data_returned} entries "
                    "were found"
                )
            return (resources[0] if resources else None), data_returned, False, []
        return resources, data_returned, offset + limit < data_returned, []

    def requested_fields(self, params: Params) -> set[str]:
        """As `NomadAdapter.requested_fields`, but by default without the
        per-frame properties, which are read from every stored system."""
        fields = super().requested_fields(params)
        if not getattr(params, "response_fields", ""):
            fields -= set(FRAME_SOURCES)
        return fields

    @staticmethod
    def dimension_slices(params: Params) -> dict[str, Slice]:
        """The parsed ``dimension_slices``, by dimension name.

        Raises:
            BadRequest: ``dimension_slices`` is malformed, or names a dimension
                that no property of a trajectory has.
        """
        slices = parse_dimension_slices(getattr(params, "dimension_slices", ""))
        unknown = sorted(set(slices) - _DIMENSIONS)
        if unknown:
            raise BadRequest(
                detail=f"`dimension_slices` names unknown dimension(s) {unknown}; "
                f"the dimensions of a trajectory are {sorted(_DIMENSIONS)}."
            )
        return slices

    def to_trajectory(self, doc: dict[str, Any]) -> dict[str, Any]:
        """A NOMAD search document (flattened) as an OPTIMADE trajectory
        resource, before `add_frames`."""
        resource = self.to_structure(doc)
        resource["type"] = "trajectories"
        # One item stands for every frame: OPTIMADE's compact format for a
        # value that is constant along the frames.
        resource["attributes"]["structure_features"] = [[]]
        return resource

    # ---- NOMAD ----

    @staticmethod
    def systems(entry: dict[str, Any] | None) -> list[dict[str, Any] | None]:
        """The systems of `entry`, an item of a Graph API ``entries`` answer.
        NOMAD answers with the list up to the last system asked for, holding
        `None` for those not asked for, so each system sits at its own
        index."""
        run = ((entry or {}).get("archive") or {}).get("run") or [{}]
        return run[0].get("system") or []

    def count_frames(self, entry_ids: list[str]) -> dict[str, int]:
        """The number of systems each entry stores. Asking for the last system
        is enough: NOMAD's answer then has the length of the full list. An
        entry without systems, or one that is not visible, counts zero."""
        entries = self.post(
            "graph/query",
            {
                "entries": {
                    entry_id: {
                        "archive": {
                            "run[0]": {"system[-1]": {"atoms": {"periodic": "*"}}}
                        }
                    }
                    for entry_id in entry_ids
                }
            },
            timeout=60,
        )["entries"]
        return {
            entry_id: len(self.systems(entries.get(entry_id))) for entry_id in entry_ids
        }

    def system_keys(self, indexes: range) -> list[str]:
        """The keys that ask NOMAD for the systems at `indexes`. NOMAD's range
        includes its stop, as OPTIMADE's does, but has no step: a stepped
        selection is asked for index by index, up to `max_index_keys`."""
        if not indexes:
            return []
        if indexes.step == 1 or len(indexes) > self.max_index_keys:
            return [f"system[{indexes[0]}:{indexes[-1]}]"]
        return [f"system[{index}]" for index in indexes]

    def systems_read(self, indexes: range) -> int:
        """The number of systems NOMAD reads for `system_keys(indexes)`."""
        if not indexes:
            return 0
        if indexes.step == 1 or len(indexes) > self.max_index_keys:
            return indexes[-1] - indexes[0] + 1
        return len(indexes)

    def fetch_frames(
        self, selected: dict[str, range], sources: set[str]
    ) -> dict[str, list[dict[str, Any]]]:
        """The atoms of the systems at the indexes `selected` gives per entry,
        in that order, limited to the quantities `sources`. A system without
        atoms gives an empty dict."""
        required = {"atoms": dict.fromkeys(sorted(sources), "*")}
        request = {
            entry_id: {
                "archive": {
                    "run[0]": dict.fromkeys(self.system_keys(indexes), required)
                }
            }
            for entry_id, indexes in selected.items()
            if indexes
        }

        entries = {}
        if request:
            entries = self.post("graph/query", {"entries": request}, timeout=60)[
                "entries"
            ]

        frames = {}
        for entry_id, indexes in selected.items():
            systems = self.systems(entries.get(entry_id))
            frames[entry_id] = [
                ((systems[index] if index < len(systems) else None) or {}).get("atoms")
                or {}
                for index in indexes
            ]
        return frames

    # ---- Trajectory mapping ----

    def frame_value(self, field: str, atoms: dict[str, Any]) -> Any:
        """The value of the per-frame `field` for the system with `atoms`, or
        `None` when the system lacks the quantity the field is built from."""
        source = atoms.get(FRAME_SOURCES[field])
        if source is None:
            return None
        if field in ("lattice_vectors", "cartesian_site_positions"):
            # Archives store SI units; OPTIMADE uses angstrom.
            return [[coord * _METER_TO_ANGSTROM for coord in row] for row in source]
        if field == "species":
            return self.species(source)
        if field == "nsites":
            return len(source)
        if field == "dimension_types":
            return [int(value) for value in source]
        if field == "nperiodic_dimensions":
            return sum(bool(value) for value in source)
        return source

    def add_frames(
        self,
        trajectories: list[dict[str, Any]],
        docs: list[dict[str, Any]],
        fields: set[str],
        slices: dict[str, Slice],
    ) -> None:
        """Set on `trajectories` what only the archive holds: the number of
        frames, the reference frame, and the requested per-frame properties,
        cut as `slices` asks. `docs` are the search documents the
        trajectories were made from, in the same order.

        Raises:
            BadRequest: The request covers more than `max_frame_values`.
        """
        frame_fields = sorted(fields & set(FRAME_SOURCES))
        entry_ids = [resource["id"] for resource in trajectories]
        counts = self.count_frames(entry_ids)

        frames: dict[str, list[dict[str, Any]]] = {}
        if frame_fields:
            frame_slice = slices.get("dim_frames", Slice())
            selected = {
                entry_id: frame_slice.indexes(counts[entry_id])
                for entry_id in entry_ids
            }
            sources = {FRAME_SOURCES[field] for field in frame_fields}
            per_site = bool(sources & {"positions", "labels"})
            values = sum(
                self.systems_read(selected[entry_id])
                * ((doc.get(NSITES) or 1) if per_site else 1)
                for entry_id, doc in zip(entry_ids, docs)
            )
            if values > self.max_frame_values:
                raise BadRequest(
                    detail=f"The request reads {values} values along the frames "
                    f"({'sites times frames' if per_site else 'frames'}); the "
                    f"limit is {self.max_frame_values}. Request fewer frames of "
                    "one trajectory with `dimension_slices=dim_frames[<start>:"
                    "<stop>:<step>]`, or fewer entries per page."
                )
            frames = self.fetch_frames(selected, sources)

        # A slice along the frames is applied by the fetch itself.
        inner_slices = {
            name: slice_ for name, slice_ in slices.items() if name != "dim_frames"
        }

        for resource, doc in zip(trajectories, docs):
            attributes = resource["attributes"]
            count = counts[resource["id"]]
            attributes["nframes"] = count or None

            if "reference_frames" in fields and count:
                # The frame the structure with the same `id` holds.
                frame = range(count)[self.default_frame(doc.get(WORKFLOW_NAME))]
                attributes["reference_frames"] = take(
                    [frame], TRAJECTORY_DIMENSIONS["reference_frames"], slices
                )

            for field in frame_fields:
                attributes[field] = take(
                    [
                        self.frame_value(field, atoms)
                        for atoms in frames[resource["id"]]
                    ],
                    TRAJECTORY_DIMENSIONS[field],
                    inner_slices,
                )

    @staticmethod
    def property_metadata(
        resource: dict[str, Any], fields: set[str], slices: dict[str, Slice]
    ) -> dict[str, Any]:
        """The ``list_axes`` of each returned list property of `resource`: per
        dimension its name, that it can be sliced, its length where known, and
        the slice the request asked for, if any."""
        nframes = resource["attributes"].get("nframes")
        metadata = {}
        for field, axes in TRAJECTORY_DIMENSIONS.items():
            if field not in fields:
                continue
            list_axes = []
            for name in axes:
                axis: dict[str, Any] = {"dimension_name": name, "sliceable": True}
                length = nframes if name == "dim_frames" else _FIXED_LENGTHS.get(name)
                if length is not None:
                    axis["length"] = length
                if name in slices:
                    axis["requested_slice"] = slices[name].as_requested()
                list_axes.append(axis)
            metadata[field] = {"list_axes": list_axes}
        return metadata
