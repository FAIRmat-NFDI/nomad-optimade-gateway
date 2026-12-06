import re
from collections import Counter
from typing import Any, Optional

import requests
from optimade.models import EntryResource
from optimade.models.utils import CHEMICAL_SYMBOLS
from optimade.server.entry_collections import EntryCollection, PaginationMechanism
from optimade.server.logger import get_logger
from optimade.server.mappers import BaseResourceMapper
from optimade.server.query_params import EntryListingQueryParams, SingleEntryQueryParams

from gateway.exceptions import BadGateway, GatewayTimeout, TooManyRequests
from gateway.utils.filtertransformers import NomadGraphTransformer

_METER_TO_ANGSTROM = 1e10

_SPECIES_LABEL_RE = re.compile(r"([A-Z][a-z]?)")

_ATOMS_REQUIRED = {
    "positions": "*",
    "labels": "*",
    "lattice_vectors": "*",
    "periodic": "*",
}

# The search quantity that tells which of an entry's systems is served.
_WORKFLOW_NAME = "results.method.workflow_name"

# OPTIMADE fields whose values exist only in the archive, in the atoms of one
# of the entry's systems (`run[0].system[i].atoms`): they are not search
# quantities and cannot be aliased (an alias would push them into
# `required.include` and 422 the whole search). They are served through a
# second Graph API fetch instead.
_ARCHIVE_ONLY_FIELDS = {
    "lattice_vectors",
    "cartesian_site_positions",
    "species_at_sites",
    "dimension_types",
    "species",
}

# `elements_ratios` responses are computed from the fetched `species_at_sites`
# (the same derivation NOMAD's own `OptimadeNormalizer` used), so it shares the
# archive fetch; its *filters* go through the config alias to the indexed
# `results.material.elemental_composition.atomic_fraction` leaf instead.
_ARCHIVE_COMPUTED_FIELDS = {"elements_ratios"}


class NomadGraphCollection(EntryCollection):
    """Queries NOMAD's own Graph API (`POST {nomad_api_url}/graph/query`) instead of
    a private Elasticsearch index.

    OPTIMADE filters are compiled locally into NOMAD's own native search criteria
    dict by `NomadGraphTransformer`, targeting `results.material` (NOMAD's regular,
    actively-maintained materials data) rather than NOMAD's `optimade_filter` query
    criterion, which queries the `OptimadeEntry` section slated for deprecation.
    """

    pagination_mechanism = PaginationMechanism("page_offset")

    def __init__(
        self,
        name: str,
        resource_cls: type[EntryResource],
        resource_mapper: BaseResourceMapper,
        config: Any,
        nomad_api_url: str,
        nomad_api_token: str | None = None,
        session: Optional["requests.Session"] = None,
        filter_locked: dict[str, Any] | None = None,
    ):
        """`config`: what optimade's `EntryCollection` reads (provider prefix
        and fields, page limits, ``validate_api_response``). `nomad_api_url`
        (with an optional bearer `nomad_api_token`): the NOMAD API queried.
        `filter_locked`: NOMAD query criteria AND-ed with every request's
        filter, restricting which NOMAD entries this collection exposes (e.g.
        only metal-organic frameworks).
        """
        super().__init__(
            resource_cls=resource_cls,
            resource_mapper=resource_mapper,
            transformer=NomadGraphTransformer(mapper=resource_mapper),
            config=config,
        )

        self.config = config
        self.nomad_api_url = nomad_api_url
        self.name = name
        self.filter_locked = filter_locked or {}

        self.session = session or requests.Session()
        if nomad_api_token:
            self.session.headers["Authorization"] = f"Bearer {nomad_api_token}"

        get_logger().info("Using: NOMAD Graph API backend at %s", nomad_api_url)

    def handle_query_params(
        self, params: EntryListingQueryParams | SingleEntryQueryParams
    ) -> dict[str, Any]:
        criteria = super().handle_query_params(params)
        # `find()` pops `criteria["fields"]` before `_run_db_query` sees it;
        # keep a copy so the archive fetch can be skipped when no archive-only
        # field was requested.
        criteria["response_fields"] = set(criteria.get("fields") or ())
        return criteria

    def count(self, *args: Any, **kwargs: Any) -> int:
        raise NotImplementedError

    def __len__(self) -> int:
        response = self._graph_search(
            {
                "owner": "public",
                "query": self._with_filter_locked({}),
                "pagination": {"page_size": 1},
                "required": {"include": ["entry_id"]},
            }
        )
        m_response, _ = self._split_search_response(response)
        return m_response.get("pagination", {}).get("total", 0)

    def insert(self, data: list[EntryResource | dict]) -> None:
        raise NotImplementedError(
            "NomadGraphCollection is a read-only translation of NOMAD's own API "
            "and cannot insert data."
        )

    def _with_filter_locked(self, query: dict[str, Any]) -> dict[str, Any]:
        """Restricts a NOMAD query dict to this collection's `filter_locked`."""
        if not self.filter_locked:
            return query
        if not query:
            return dict(self.filter_locked)
        return {"and": [self.filter_locked, query]}

    def _post(self, path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        """POSTs `body` to the NOMAD API at `path` and returns the decoded answer.

        Raises:
            GatewayTimeout: NOMAD did not answer within `timeout` seconds, or
                answered 504.
            TooManyRequests: NOMAD answered 429; its `Retry-After` header, if
                any, is passed on.
            BadGateway: NOMAD could not be reached, or answered with another
                server error (5xx).
            requests.HTTPError: NOMAD rejected the request (4xx other than
                429): an error in the request this gateway built.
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

    def _graph_search(self, metadata_query: dict[str, Any]) -> dict[str, Any]:
        """POSTs a `search`-rooted request to NOMAD's Graph API and returns the
        `search` node of the response: a dict mapping matched `entry_id`s to their
        (metadata-only) documents, plus a sibling `m_response` key carrying
        response metadata (including `pagination`) - confirmed against a live
        NOMAD instance, not assumed.
        """
        return self._post(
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

    @staticmethod
    def _split_search_response(
        search_response: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Splits a `_graph_search()` result into its `m_response` metadata
        (containing `pagination`) and the list of matched entry documents.
        """
        m_response = search_response.get("m_response", {})
        entries = [doc for key, doc in search_response.items() if key != "m_response"]
        return m_response, entries

    @classmethod
    def _flatten(cls, doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
        """Flattens nested dicts into dotted keys (`{"results": {"material":
        {"elements": [...]}}}` -> `{"results.material.elements": [...]}`), which
        is the shape `map_back()`'s aliases match against. Lists and scalars are
        kept as-is. Already-flat docs pass through unchanged.
        """
        flat: dict[str, Any] = {}
        for key, value in doc.items():
            dotted = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                flat.update(cls._flatten(value, dotted))
            else:
                flat[dotted] = value
        return flat

    @staticmethod
    def _default_frame(workflow_name: str | None) -> int:
        """The index in `run[0].system` of the system served as the entry's
        structure: the first one for molecular dynamics (the starting
        configuration), the last one otherwise (for a geometry optimisation,
        the relaxed structure)."""
        molecular_dynamics = ("MolecularDynamics", "molecular_dynamics")
        return 0 if workflow_name in molecular_dynamics else -1

    def _fetch_archives(self, frames: dict[str, int]) -> dict[str, dict[str, Any]]:
        """Fetches the atoms of one system per entry (`run[0].system[i].atoms`,
        with `frames` giving entry_id -> `i`) for the given page of entries in
        one Graph API call (`entries` by id). Returns entry_id -> atoms dict
        (empty when an entry has no system).

        NOMAD's `/entries/archive/query` returns the same sections, but is
        rate-limited in production (one connection in flight, a new one every
        5 seconds): requests through it timed out or failed with 429.
        """
        entries = self._post(
            "graph/query",
            {
                "entries": {
                    entry_id: {
                        "archive": {
                            "run[0]": {f"system[{frame}]": {"atoms": _ATOMS_REQUIRED}}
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
            system = run[0].get("system") or [{}]
            archives[entry_id] = system[frames[entry_id]].get("atoms") or {}
        return archives

    def _augment_from_archive(
        self, results: list[dict[str, Any]], requested_fields: set[str]
    ) -> None:
        """Merges archive-only structural fields into the search-result docs,
        under their bare OPTIMADE names (no alias exists for them, so
        `map_back()` passes them through into `attributes` unchanged).
        """
        frames = {
            doc["entry_id"]: self._default_frame(doc.get(_WORKFLOW_NAME))
            for doc in results
            if doc.get("entry_id")
        }
        if not frames:
            return
        archives = self._fetch_archives(frames)

        ratios_key = self.resource_mapper.get_backend_field("elements_ratios")

        for doc in results:
            atoms = archives.get(doc.get("entry_id"), {})

            # Archives store SI units; OPTIMADE structures use angstrom.
            for field, key in (
                ("lattice_vectors", "lattice_vectors"),
                ("cartesian_site_positions", "positions"),
            ):
                value = atoms.get(key)
                if field in requested_fields and value is not None:
                    doc[field] = [
                        [coord * _METER_TO_ANGSTROM for coord in row] for row in value
                    ]

            labels = atoms.get("labels")
            if "species_at_sites" in requested_fields and labels is not None:
                doc["species_at_sites"] = labels

            periodic = atoms.get("periodic")
            if "dimension_types" in requested_fields and periodic is not None:
                doc["dimension_types"] = [int(value) for value in periodic]

            if "species" in requested_fields and labels:
                doc["species"] = self._species(labels)

            if "elements_ratios" in requested_fields:
                ratios = self._elements_ratios(labels)
                if ratios is not None:
                    # Overwrite the aliased backend key: the raw
                    # `atomic_fraction` list retrieved via the search index has
                    # no guaranteed ordering relative to `elements`.
                    doc[ratios_key] = ratios

    @staticmethod
    def _species(labels: list[str]) -> list[dict[str, Any]]:
        """One OPTIMADE species per distinct site label, in order of first
        appearance. Its chemical symbol is the element the label starts with,
        or "X" when it starts with none."""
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
    def _elements_ratios(species_at_sites: list[str] | None) -> list[float] | None:
        """Element ratios from per-site species labels, ordered to match the
        alphabetically sorted `elements` list (the OPTIMADE convention).
        """
        if not species_at_sites:
            return None
        symbols = []
        for label in species_at_sites:
            match = _SPECIES_LABEL_RE.match(label)
            symbols.append(match.group(1) if match else label)
        counts = Counter(symbols)
        total = sum(counts.values())
        return [counts[element] / total for element in sorted(counts)]

    def _run_db_query(
        self, criteria: dict[str, Any], single_entry: bool = False
    ) -> tuple[list[dict[str, Any]], int | None, bool]:
        # `criteria["filter"]` is already a NOMAD-native query dict, compiled by
        # `NomadGraphTransformer` (or `{}` if no filter was given).
        query = self._with_filter_locked(criteria.get("filter") or {})

        limit = criteria.get("limit", self.config.page_limit)
        page_offset = criteria.get("skip", 0) or 0
        pagination: dict[str, Any] = {"page_size": limit, "page_offset": page_offset}

        sort = list(criteria.get("sort") or [])
        if sort:
            field, sort_dir = sort[0]
            pagination["order_by"] = field
            pagination["order"] = "desc" if sort_dir == -1 else "asc"

        # As with the Mongo/Elasticsearch backends: fetch all fields known to the
        # mapper and let `EntryCollection.find()` trim to the requested subset.
        # Unlike Mongo/ES though, NOMAD validates `required.include` against its own
        # registered search quantities and rejects anything else with a 422
        # ("X is not a doc quantity") - confirmed live. `self.all_fields` includes
        # every standard OPTIMADE attribute (`immutable_id`, `species`,
        # `structure_features`, optional `space_group_*` fields, etc.), most of which
        # have no configured alias and would be sent as their bare OPTIMADE name -
        # never a real NOMAD path. So only fields with an actual alias/mapping
        # (`get_backend_field(field) != field`) are included; `type`/`relationships`/
        # `links` are also excluded outright, since they're pure OPTIMADE/JSON:API
        # concepts with no backend quantity at all (`type` is synthesized in
        # `map_back()`; `relationships`/`links` aren't populated by this mapper).
        non_backend_fields = self.resource_mapper.TOP_LEVEL_NON_ATTRIBUTES_FIELDS - {
            "id"
        }
        all_aliased_fields = sorted(
            {
                self.resource_mapper.get_backend_field(field)
                for field in self.all_fields
                if field not in non_backend_fields
                and self.resource_mapper.get_backend_field(field) != field
            }
        )

        response = self._graph_search(
            {
                "owner": "public",
                "query": query,
                "pagination": pagination,
                "required": {"include": [*all_aliased_fields, _WORKFLOW_NAME]},
            }
        )

        m_response, results = self._split_search_response(response)
        pagination_response = m_response.get("pagination", {})

        # NOMAD returns nested JSON; map_back's aliases match dotted keys.
        results = [self._flatten(doc) for doc in results]

        requested_fields: set[str] = criteria.get("response_fields") or set()

        if results and requested_fields & (
            _ARCHIVE_ONLY_FIELDS | _ARCHIVE_COMPUTED_FIELDS
        ):
            self._augment_from_archive(results, requested_fields)
        for doc in results:
            doc.pop(_WORKFLOW_NAME, None)

        if "structure_features" in requested_fields:
            # No NOMAD equivalent exists; NOMAD's own embedded OPTIMADE
            # implementation also serves a constant empty list
            # (nomad/normalizing/optimade.py). The filter side is handled
            # consistently in NomadGraphTransformer.
            for doc in results:
                doc["structure_features"] = []

        data_returned = pagination_response.get("total")
        if data_returned is None:
            data_returned = len(results)

        if single_entry:
            more_data_available = False
        else:
            more_data_available = page_offset + limit < data_returned

        return results, data_returned, more_data_available
