"""The adapter: runs a request's query against NOMAD and turns the results
into OPTIMADE structures.

`NomadAdapter` is the `gateway.routers.structures.StructuresAdapter` of a NOMAD
database: it checks the request's query parameters, asks NOMAD's API for the
matching entries (translating fields and the ``filter`` with its
`gateway.nomad.NomadFilters`) and maps each NOMAD document to an OPTIMADE
structure resource, with only the requested fields.
"""

import re
import warnings
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import requests
from fastapi import Request
from optimade.exceptions import BadRequest, Forbidden, NotFound
from optimade.models.utils import CHEMICAL_SYMBOLS
from optimade.server.query_params import EntryListingQueryParams, SingleEntryQueryParams
from optimade.warnings import (
    QueryParamNotUsed,
    UnknownProviderProperty,
    UnknownProviderQueryParameter,
)

from gateway.exceptions import BadGateway, GatewayTimeout, TooManyRequests
from gateway.nomad.filters import NomadFilters

__all__ = ("ARCHIVE_FIELDS", "WORKFLOW_NAME", "NomadAdapter")

ARCHIVE_FIELDS = frozenset(
    {
        "lattice_vectors",
        "cartesian_site_positions",
        "species_at_sites",
        "dimension_types",
        "species",
        "elements_ratios",
    }
)
"""The default `NomadAdapter.archive_fields`: taken from the atoms of one of
an entry's systems (``run[0].system[i].atoms``), which are not search
quantities."""

WORKFLOW_NAME = "results.method.workflow_name"
"""The search quantity that tells which of an entry's systems is served (see
`NomadAdapter.default_frame`)."""

ATOMS_REQUIRED = {
    "positions": "*",
    "labels": "*",
    "lattice_vectors": "*",
    "periodic": "*",
}
"""The atoms quantities `NomadAdapter.fetch_archives` asks for."""

TOP_LEVEL_FIELDS = frozenset({"id", "type", "relationships", "links"})
"""Fields of a resource outside its ``attributes``; always returned."""

RELATIONSHIP_TYPES = frozenset({"references", "structures"})
"""Entry types ``include`` may name. Never queried: structures carry no
relationships, as NOMAD offers no OPTIMADE references."""

_METER_TO_ANGSTROM = 1e10

_SPECIES_LABEL_RE = re.compile(r"([A-Z][a-z]?)")

Params = EntryListingQueryParams | SingleEntryQueryParams


@dataclass(kw_only=True, eq=False)
class NomadAdapter:
    """Serves a database's structures from NOMAD.

    Create one per database with its `filters` and settings (the fields
    below); subclass it to override how it queries NOMAD (`find` and the
    steps it calls) or maps the results (`to_structure`,
    `add_archive_fields`). `connect` (called by the `gateway.nomad.NomadApp`
    it belongs to) sets the NOMAD API: until then, no query can be made.
    """

    filters: NomadFilters
    """The field mapping, and the translation of filters into NOMAD
    queries."""

    page_limit: int = 20
    """Default number of entries per page."""

    page_limit_max: int = 500
    """Largest page size a request may ask for."""

    archive_fields: frozenset[str] = ARCHIVE_FIELDS
    """OPTIMADE fields `add_archive_fields` takes from NOMAD's archive: when a
    request asks for one, the archive is fetched too."""

    # ---- Set by `connect` ----

    nomad_api_url: str = field(init=False, repr=False)
    """Base URL of the NOMAD API queried."""

    session: requests.Session = field(init=False, repr=False)
    """The HTTP session NOMAD is queried with (carrying the token, if any)."""

    def connect(self, nomad_api_url: str, token: str | None = None) -> None:
        """Query the NOMAD API at `nomad_api_url`, with bearer `token` if
        any."""
        self.nomad_api_url = nomad_api_url
        self.session = requests.Session()
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"

    # ---- Request handling ----

    def find(
        self, request: Request, params: Params
    ) -> tuple[Any, int | None, bool, list[Any]]:
        """Run the request's query: the results (one resource or None for a
        single entry, else a list), the number returned, whether more are
        available, and the ``included`` resources."""
        self.check_query_params(request, params)
        if getattr(params, "response_format", "json") != "json":
            raise BadRequest(
                detail=f"Response format {params.response_format} is not "
                "supported, please use response_format='json'"
            )
        self.check_include(params)
        single = isinstance(params, SingleEntryQueryParams)
        fields = self.requested_fields(params)
        limit, offset = self.page(request, params)

        archive = bool(fields & self.archive_fields)
        include = self.filters.backend_fields(fields | {"id"})
        if archive:
            include.append(WORKFLOW_NAME)

        docs, total = self.search(
            self.filters.to_query(getattr(params, "filter", None)),
            limit=limit,
            offset=offset,
            sort=self.sort(params),
            include=include,
        )
        docs = [self.serve_properties(self.flatten(doc)) for doc in docs]
        resources = [self.to_structure(doc) for doc in docs]
        if resources and archive:
            frames = {
                resource["id"]: self.default_frame(doc.get(WORKFLOW_NAME))
                for resource, doc in zip(resources, docs)
                if resource["id"]
            }
            self.add_archive_fields(resources, fields, frames)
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

    def count(self) -> int:
        """How many NOMAD entries this database serves (``data_available``)."""
        _, total = self.search(
            self.filters.to_query(None), limit=1, include=["entry_id"]
        )
        return total or 0

    def check_query_params(self, request: Request, params: Params) -> None:
        """Reject query parameters the endpoint does not know, except another
        provider's (``_<prefix>_...``, ignored with a warning)."""
        unknown = []
        for param in request.query_params:
            if param in params.unsupported_params:
                warnings.warn(
                    f"The query parameter {param!r} is not supported by this "
                    "server and has been ignored.",
                    QueryParamNotUsed,
                )
            if hasattr(params, param):
                continue
            if len(param.split("_")) > 2 and self.filters.is_other_provider_field(
                param
            ):
                warnings.warn(
                    f"The query parameter {param!r} is unrecognised and has been "
                    "ignored.",
                    UnknownProviderQueryParameter,
                )
            else:
                unknown.append(param)
        if unknown:
            raise BadRequest(
                f"The query parameter(s) '{unknown}' are not recognised by this "
                "endpoint."
            )

    def check_include(self, params: Params) -> None:
        """Reject an ``include`` naming no relationship type."""
        for entry_type in filter(None, getattr(params, "include", "").split(",")):
            if entry_type not in RELATIONSHIP_TYPES:
                raise BadRequest(
                    detail=f"'{entry_type}' cannot be identified as a valid "
                    "relationship type. Known relationship types: "
                    f"{sorted(RELATIONSHIP_TYPES)}"
                )

    def requested_fields(self, params: Params) -> set[str]:
        """The attributes to return: those in ``response_fields``, or all."""
        attribute_fields = self.filters.attribute_fields
        if not getattr(params, "response_fields", ""):
            return attribute_fields
        fields = set(params.response_fields.split(",")) - TOP_LEVEL_FIELDS
        unknown = fields - attribute_fields
        if bad := {f for f in unknown if not f.startswith("_")}:
            raise BadRequest(
                detail="Unrecognised OPTIMADE field(s) in requested "
                f"`response_fields`: {bad}."
            )
        if own := {f for f in unknown if not self.filters.is_other_provider_field(f)}:
            warnings.warn(
                "Unrecognised field(s) for this provider requested in "
                f"`response_fields`: {own}.",
                UnknownProviderProperty,
            )
        return fields

    def sort(self, params: Params) -> tuple[str, str] | None:
        """The NOMAD quantity and order (``asc``/``desc``) to sort by, if any.
        NOMAD sorts by one quantity: further ones are ignored."""
        spec = [f for f in getattr(params, "sort", "").split(",") if f]
        if not spec:
            return None
        if len(spec) > 1:
            warnings.warn(
                f"Only sorting by one field is supported: sorted by {spec[0]!r}.",
                QueryParamNotUsed,
            )
        name = spec[0].lstrip("-")
        order = "desc" if spec[0].startswith("-") else "asc"
        if name not in self.filters.attribute_fields | {"id"}:
            detail = f"Unable to sort on unknown field '{name}'"
            if not self.filters.is_other_provider_field(name):
                raise BadRequest(detail=detail)
            warnings.warn(detail, QueryParamNotUsed)
            return None
        backend = self.filters.backend_field(name)
        if backend is None:
            raise NotImplementedError(f"Sorting on {name!r} is not supported.")
        return backend, order

    def page(self, request: Request, params: Params) -> tuple[int, int]:
        """The page size and the offset of its first entry."""
        limit = self.page_limit
        if "page_limit" in request.query_params:
            limit = params.page_limit  # type: ignore[union-attr]
        if limit > self.page_limit_max:
            raise Forbidden(
                detail=f"Max allowed page_limit is {self.page_limit_max}, you "
                f"requested {limit}"
            )

        given = [
            key
            for key in ("page_offset", "page_number", "page_above")
            if key in request.query_params
        ]
        if len(given) > 1:
            warnings.warn(
                "Multiple pagination keys were provided, only using the first one "
                "of 'page_offset', 'page_number' or 'page_above'",
                QueryParamNotUsed,
            )
        first = given[0] if given else None
        offset = 0
        if first == "page_offset":
            offset = params.page_offset  # type: ignore[union-attr]
        elif first == "page_number":
            number = params.page_number  # type: ignore[union-attr]
            if number < 1:
                warnings.warn(
                    f"'page_number' is 1-based, using 'page_number=1' instead of "
                    f"{number}",
                    QueryParamNotUsed,
                )
                number = 1
            offset = (number - 1) * limit
        elif first == "page_above":
            warnings.warn(
                "'page_above' is not supported: the first page is returned.",
                QueryParamNotUsed,
            )
        return limit, offset

    def next_page_params(
        self, params: EntryListingQueryParams, results: list[Any]
    ) -> dict[str, list[str]]:
        """The query parameters that select the page after `results`."""
        if params.page_number is not None:
            return {"page_number": [str(max(params.page_number, 1) + 1)]}
        return {"page_offset": [str(params.page_offset + len(results))]}

    # ---- NOMAD ----

    def post(self, path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        """POST `body` to the NOMAD API at `path` and return the decoded answer.

        Raises:
            GatewayTimeout: NOMAD did not answer within `timeout` seconds, or
                answered 504.
            TooManyRequests: NOMAD answered 429; its ``Retry-After`` header, if
                any, is passed on.
            BadGateway: NOMAD could not be reached, or answered with another
                server error (5xx).
            requests.HTTPError: NOMAD rejected the request (4xx other than
                429): an error in the request the gateway built (500).
        """
        try:
            response = self.session.post(
                f"{self.nomad_api_url}/{path}", json=body, timeout=timeout
            )
        except requests.Timeout as exc:
            raise GatewayTimeout(
                detail=f"NOMAD did not answer within {timeout} s."
            ) from exc
        except requests.ConnectionError as exc:
            raise BadGateway(detail="NOMAD could not be reached.") from exc

        status = response.status_code
        if status == 429:
            retry_after = response.headers.get("Retry-After")
            raise TooManyRequests(
                detail="NOMAD's rate limit was exceeded.",
                headers={"Retry-After": retry_after} if retry_after else None,
            )
        if status == 504:
            raise GatewayTimeout(detail="NOMAD answered 504 Gateway Timeout.")
        if status >= 500:
            raise BadGateway(detail=f"NOMAD answered {status}.")
        response.raise_for_status()
        return response.json()

    def search(
        self,
        query: dict[str, Any],
        *,
        limit: int,
        offset: int = 0,
        sort: tuple[str, str] | None = None,
        include: list[str],
    ) -> tuple[list[dict[str, Any]], int | None]:
        """One page of the NOMAD entries matching `query`, with the quantities
        `include`, and how many match in all (from NOMAD's Graph API)."""
        pagination: dict[str, Any] = {"page_size": limit, "page_offset": offset}
        if sort:
            pagination["order_by"], pagination["order"] = sort
        metadata_query = {
            "owner": "public",
            "query": query,
            "pagination": pagination,
            # NOMAD rejects (422) any name that is not one of its search
            # quantities, so only mapped fields are asked for.
            "required": {"include": include},
        }
        # The matched entries by `entry_id`, plus the response's metadata.
        result = self.post(
            "graph/query",
            {
                "search": {
                    "m_request": {"query": metadata_query},
                    # Without a request for each matched entry ("*"), NOMAD
                    # returns only `entry_id -> entry_id` strings, not documents.
                    "*": {"m_request": {"directive": "plain"}},
                }
            },
            timeout=30,
        )["search"]
        m_response = result.pop("m_response", {})
        return list(result.values()), m_response.get("pagination", {}).get("total")

    @staticmethod
    def default_frame(workflow_name: str | None) -> int:
        """The index in ``run[0].system`` of the system served as an entry's
        structure: the first one for molecular dynamics (the starting
        configuration), the last one otherwise (for a geometry optimisation,
        the relaxed structure)."""
        return 0 if workflow_name in ("MolecularDynamics", "molecular_dynamics") else -1

    def fetch_archives(self, frames: dict[str, int]) -> dict[str, dict[str, Any]]:
        """The atoms of one system per entry (``run[0].system[i].atoms``, with
        `frames` giving entry id -> ``i``; empty when an entry has no system),
        in one Graph API call (``entries`` by id).

        NOMAD's ``/entries/archive/query`` returns the same sections, but is
        rate-limited in production (one connection in flight, a new one every
        5 seconds): requests through it timed out or failed with 429."""
        if not frames:
            return {}
        entries = self.post(
            "graph/query",
            {
                "entries": {
                    entry_id: {
                        "archive": {
                            "run[0]": {f"system[{frame}]": {"atoms": ATOMS_REQUIRED}}
                        }
                    }
                    for entry_id, frame in frames.items()
                }
            },
            timeout=60,
        )["entries"]

        archives: dict[str, dict[str, Any]] = {}
        for entry_id, entry in entries.items():
            run = (entry.get("archive") or {}).get("run") or [{}]
            # NOMAD answers with the list of systems, holding `None` for those
            # not asked for, so the system sits at the index it was asked at.
            systems = run[0].get("system") or [{}]
            archives[entry_id] = (systems[frames[entry_id]] or {}).get("atoms") or {}
        return archives

    # ---- Structure mapping ----

    @classmethod
    def flatten(cls, doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
        """Nested dicts as dotted keys (``{"results": {"material": {"elements":
        [...]}}}`` -> ``{"results.material.elements": [...]}``), the shape
        the field mapping names NOMAD quantities in. Lists and scalars are
        kept as-is."""
        flat: dict[str, Any] = {}
        for key, value in doc.items():
            dotted = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                flat.update(cls.flatten(value, dotted))
            else:
                flat[dotted] = value
        return flat

    def serve_properties(self, doc: dict[str, Any]) -> dict[str, Any]:
        """`doc` (flattened, see `flatten`) with the provider properties that
        are not served as NOMAD returns them rewritten: those inside a
        repeating section become one list per quantity (with None where a
        section lacks it), those served in another unit are converted from SI,
        and NOMAD's values for "not determined" become None."""
        properties = self.filters.provider_fields
        sections = {p.records for p in properties if p.records}
        records = {section: doc.pop(section, None) for section in sections}
        for p in properties:
            if p.records and records[p.records] is not None:
                key = p.nomad_path[len(p.records) + 1 :]
                doc[p.nomad_path] = [
                    self.flatten(record).get(key) for record in records[p.records]
                ]

            factor = p.si_factor
            value = doc.get(p.nomad_path)
            if factor != 1.0 and value is not None:
                if isinstance(value, list):
                    value = [None if item is None else item / factor for item in value]
                else:
                    value = value / factor
                doc[p.nomad_path] = value

            if p.unknown_values and doc.get(p.nomad_path) in p.unknown_values:
                doc[p.nomad_path] = None
        return doc

    def to_structure(self, doc: dict[str, Any]) -> dict[str, Any]:
        """A NOMAD search document (flattened, see `flatten`) as an OPTIMADE
        structure resource: ``id``, ``type`` and the ``attributes`` it has a
        value for."""
        values = {
            name: doc[backend]
            for name, backend in self.filters.field_map.items()
            if backend in doc
        }
        attribute_fields = self.filters.attribute_fields
        attributes = {
            name: value for name, value in values.items() if name in attribute_fields
        }
        # No NOMAD equivalent exists; NOMAD's own embedded OPTIMADE
        # implementation also serves a constant empty list. Filters on it are
        # handled consistently by `NomadFilterTransformer`.
        attributes["structure_features"] = []
        return {"id": values.get("id"), "type": "structures", "attributes": attributes}

    def add_archive_fields(
        self,
        structures: list[dict[str, Any]],
        fields: set[str],
        frames: dict[str, int],
    ) -> None:
        """Set the requested `fields` that only NOMAD's archive has on
        `structures`: from the atoms of the system `frames` names for each
        (see `fetch_archives`), fetched for all of them in one request."""
        archives = self.fetch_archives(frames)
        for resource in structures:
            atoms = archives.get(resource["id"], {})
            attributes = resource["attributes"]

            # Archives store SI units; OPTIMADE structures use angstrom.
            for name, key in (
                ("lattice_vectors", "lattice_vectors"),
                ("cartesian_site_positions", "positions"),
            ):
                value = atoms.get(key)
                if name in fields and value is not None:
                    attributes[name] = [
                        [coord * _METER_TO_ANGSTROM for coord in row] for row in value
                    ]

            labels = atoms.get("labels")
            if "species_at_sites" in fields and labels is not None:
                attributes["species_at_sites"] = labels

            periodic = atoms.get("periodic")
            if "dimension_types" in fields and periodic is not None:
                attributes["dimension_types"] = [int(value) for value in periodic]

            if "species" in fields and labels:
                attributes["species"] = self.species(labels)

            if "elements_ratios" in fields:
                # Replaces the indexed ``atomic_fraction`` list, whose order
                # need not match the sorted ``elements``.
                ratios = self.elements_ratios(labels)
                if ratios is not None:
                    attributes["elements_ratios"] = ratios

    @staticmethod
    def species(labels: list[str]) -> list[dict[str, Any]]:
        """One OPTIMADE species per distinct site label, in order of first
        appearance. Its chemical symbol is the element the label starts with,
        or ``"X"`` when it starts with none."""
        species = []
        for label in dict.fromkeys(labels):
            match = _SPECIES_LABEL_RE.match(label)
            symbol = match.group(1) if match else None
            species.append(
                {
                    "name": label,
                    "chemical_symbols": [symbol if symbol in CHEMICAL_SYMBOLS else "X"],
                    "concentration": [1.0],
                }
            )
        return species

    @staticmethod
    def elements_ratios(species_at_sites: list[str] | None) -> list[float] | None:
        """Element ratios from per-site species labels, ordered to match the
        alphabetically sorted ``elements`` (the OPTIMADE convention)."""
        if not species_at_sites:
            return None
        symbols = []
        for label in species_at_sites:
            match = _SPECIES_LABEL_RE.match(label)
            symbols.append(match.group(1) if match else label)
        counts = Counter(symbols)
        total = sum(counts.values())
        return [counts[element] / total for element in sorted(counts)]

    @staticmethod
    def select_fields(resource: dict[str, Any], fields: set[str]) -> dict[str, Any]:
        """`resource` with exactly the attributes `fields`: the others
        dropped, missing ones null."""
        attributes = resource["attributes"]
        return {**resource, "attributes": {f: attributes.get(f) for f in fields}}
