"""The NOMAD-backed OPTIMADE database apps the gateway mounts.

The gateway (`gateway.main.OptimadeGateway`) mounts any `App`; this
module provides the one for NOMAD databases, `NomadApp`. It is self-contained:
it maps fields, runs queries against NOMAD's API and turns NOMAD documents
into OPTIMADE structures itself, using only optimade's models (plus its
filter grammar, exceptions and query-parameter models), not its mappers or
entry collections.

Each database (e.g. ``/app/calculations``, ``/app/mofs``) is an instance of
`NomadApp`, created with what differs (``name``, ``provider``, ``aliases``,
``filter_locked``, page limits, ...). A database that needs different
behaviour is an instance of a subclass that overrides the methods for it:

* filter mapping: `NomadApp.filter_field` (OPTIMADE field -> NOMAD quantity)
  and ``transformer_cls`` (operators -> NOMAD query),
* structure mapping: `NomadApp.to_structure` (NOMAD document -> OPTIMADE
  structure) and `NomadApp.add_archive_fields` (fields only NOMAD's archive
  has),
* querying: `NomadApp.find` and the steps it calls.

Every router is created by a factory with the values it reports, and the
error responses come from `gateway.base.OptimadeApp`: nothing is read from
``request.app.state``. Only ``structures`` is backed by NOMAD, with full query
support; ``links`` (fixed at start-up; a ``filter`` gets 501) and
``references`` (always empty) are static.
"""

import dataclasses
import re
import warnings
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import optimade
import requests
from fastapi import FastAPI, Request
from optimade import __api_version__
from optimade.exceptions import BadRequest, Forbidden, NotFound
from optimade.filterparser import LarkParser
from optimade.models import (
    Provider,
    StructureResourceAttributes,
)
from optimade.server.query_params import EntryListingQueryParams, SingleEntryQueryParams
from optimade.server.routers import versions
from optimade.server.routers.utils import JSONAPIResponse
from optimade.warnings import (
    QueryParamNotUsed,
    UnknownProviderProperty,
    UnknownProviderQueryParameter,
)
from pydantic import AnyHttpUrl

from gateway import VERSIONED
from gateway.base import OptimadeApp
from gateway.routers import info, landing, references, structures
from gateway.routers import links as links_router
from gateway.utils.filtertransformers import FilterField, NomadFilterTransformer

if TYPE_CHECKING:
    from gateway.main import OptimadeGateway

__all__ = ("SCHEMA_URL", "NomadApp")

SCHEMA_URL = f"https://schemas.optimade.org/openapi/v{__api_version__}/optimade.json"
"""The OPTIMADE schema a database's responses report in ``meta.schema``."""

TOP_LEVEL_FIELDS = frozenset({"id", "type", "relationships", "links"})
"""Fields of a resource outside its ``attributes``; always returned."""

RELATIONSHIP_TYPES = frozenset({"references", "structures"})
"""Entry types ``include`` may name. Never queried: structures carry no
relationships, as NOMAD offers no OPTIMADE references."""

_PARSER = LarkParser()
"""optimade's filter grammar (its default version), shared by all apps."""

_METER_TO_ANGSTROM = 1e10

NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]*")
"""A database name: a single, lowercase URL path segment."""

_SPECIES_LABEL_RE = re.compile(r"([A-Z][a-z]?)")


LENGTH_ALIASES = {
    "elements": "nelements",
    "elements_ratios": "nelements",
    "cartesian_site_positions": "nsites",
    "fractional_site_positions": "nsites",
    "species_at_sites": "nsites",
}
"""The default `NomadApp.length_aliases`."""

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
"""The default `NomadApp.archive_fields`."""


@dataclass(kw_only=True, eq=False)
class NomadApp(OptimadeApp):
    """A NOMAD database, for `gateway.main.OptimadeGateway.register`: builds
    its OPTIMADE app (a `gateway.main.App`) and serves its
    ``/structures`` from NOMAD.

    Create one per database with its settings (the fields below); subclass it
    to override methods where a database needs different behaviour (see the
    module docstring).

    `create_app` sets the values only the gateway knows (`prefix`, the NOMAD
    API): until it has run, the field mapping and queries cannot be used.
    """

    # ---- Settings ----

    name: str
    """URL path segment and links `id`, e.g. ``"mofs"`` -> ``/app/mofs/v1/...``;
    lowercase letters, digits, ``_`` or ``-``."""

    provider: Provider
    """This database's provider, reported in every response's ``meta``. Its
    ``prefix`` names the provider-specific fields (``_<prefix>_...``)."""

    aliases: dict[str, str] = dataclasses.field(default_factory=dict)
    """OPTIMADE field -> NOMAD search quantity. A field without one can be
    neither filtered nor sorted on, and is only returned if
    `add_archive_fields` (or an override of `to_structure`) sets it."""

    length_aliases: dict[str, str] = dataclasses.field(
        default_factory=lambda: dict(LENGTH_ALIASES)
    )
    """OPTIMADE list field -> the OPTIMADE field holding its length, which
    ``LENGTH <field>`` filters on."""

    provider_fields: list[str] = dataclasses.field(default_factory=list)
    """NOMAD search quantities served as provider-specific fields,
    ``_<prefix>_<quantity>``."""

    filter_locked: dict[str, Any] | None = None
    """NOMAD query criteria AND-ed with every request's filter."""

    license: str | None = None
    """URL of the license of the database's data, reported by its ``/info``;
    an ``https://spdx.org/licenses/<id>`` URL also lists ``<id>`` in
    ``available_licenses``."""

    page_limit: int = 20
    """Default number of entries per page."""

    page_limit_max: int = 500
    """Largest page size a request may ask for."""

    transformer_cls: type[NomadFilterTransformer] = NomadFilterTransformer
    """Translates a parsed filter into a NOMAD query, resolving fields with
    `filter_field`."""

    archive_fields: frozenset[str] = ARCHIVE_FIELDS
    """OPTIMADE fields `add_archive_fields` takes from NOMAD's archive: when a
    request asks for one, the archive is fetched too."""

    schema_url: str = SCHEMA_URL
    """The OPTIMADE schema every response's ``meta`` reports."""

    # ---- Set by `create_app` ----

    nomad_api_url: str = dataclasses.field(init=False, repr=False)
    """Base URL of the NOMAD API queried."""

    session: requests.Session = dataclasses.field(init=False, repr=False)
    """The HTTP session NOMAD is queried with (carrying the token, if any)."""

    def __post_init__(self) -> None:
        if not NAME_PATTERN.fullmatch(self.name):
            raise ValueError(
                f"A database name must be lowercase letters, digits, '_' or '-' "
                f"(it is a URL path segment), not {self.name!r}."
            )

    # ---- Field mapping ----

    @property
    def prefix(self) -> str:
        """The provider prefix of this database's provider-specific fields."""
        return self.provider.prefix

    @property
    def field_map(self) -> dict[str, str]:
        """OPTIMADE field -> NOMAD quantity, for every field that has one:
        the provider fields, then `aliases` (which win)."""
        return {
            self.provider_field_name(field): field for field in self.provider_fields
        } | self.aliases

    def provider_field_name(self, quantity: str) -> str:
        """The OPTIMADE name of the provider field for NOMAD `quantity`."""
        return quantity if quantity.startswith("_") else f"_{self.prefix}_{quantity}"

    @property
    def attribute_fields(self) -> set[str]:
        """Every OPTIMADE attribute a structure has: the standard ones and the
        provider fields."""
        return set(StructureResourceAttributes.model_fields) | {
            self.provider_field_name(field) for field in self.provider_fields
        }

    def backend_field(self, field: str) -> str | None:
        """The NOMAD quantity of OPTIMADE `field` (a dotted subfield keeps its
        tail), or None if it has none."""
        head, _, tail = field.partition(".")
        backend = self.field_map.get(head)
        if backend is None:
            return None
        return f"{backend}.{tail}" if tail else backend

    def is_other_provider_field(self, field: str) -> bool:
        """Whether `field` is another provider's (``_<prefix>_...``, not
        this database's prefix)."""
        return field.startswith("_") and not field.startswith(f"_{self.prefix}_")

    def filter_field(self, name: str) -> FilterField:
        """How a filter uses OPTIMADE field `name`: the NOMAD quantities it
        and its length filter on. Raises `BadRequest` for an unknown field."""
        if name == "id" or name in self.attribute_fields:
            length = self.length_aliases.get(name)
            return FilterField(
                name,
                backend=self.backend_field(name),
                length_backend=self.backend_field(length) if length else None,
            )
        if self.is_other_provider_field(name):
            warnings.warn(
                UnknownProviderProperty(
                    f"Field {name!r} has an unrecognised prefix: this property "
                    "has been treated as UNKNOWN."
                )
            )
            return FilterField(name, unknown=True)
        raise BadRequest(detail=f"'{name}' is not a known or searchable quantity")

    # ---- Structure mapping ----

    def to_structure(self, doc: dict[str, Any]) -> dict[str, Any]:
        """A NOMAD search document (flattened, see `flatten`) as an OPTIMADE
        structure resource: ``id``, ``type`` and the ``attributes`` it has a
        value for."""
        values = {
            field: doc[backend]
            for field, backend in self.field_map.items()
            if backend in doc
        }
        attributes = {
            field: value
            for field, value in values.items()
            if field in self.attribute_fields
        }
        # No NOMAD equivalent exists; NOMAD's own embedded OPTIMADE
        # implementation also serves a constant empty list. Filters on it are
        # handled consistently by `NomadFilterTransformer`.
        attributes["structure_features"] = []
        return {"id": values.get("id"), "type": "structures", "attributes": attributes}

    def add_archive_fields(
        self, structures: list[dict[str, Any]], fields: set[str]
    ) -> None:
        """Set the requested `fields` that only NOMAD's archive has (its
        ``structure_original`` section, see `fetch_archives`) on `structures`,
        fetched for all of them in one request."""
        archives = self.fetch_archives([s["id"] for s in structures if s["id"]])
        for resource in structures:
            structure = archives.get(resource["id"], {})
            attributes = resource["attributes"]

            # Archives store SI units; OPTIMADE structures use angstrom.
            for field in ("lattice_vectors", "cartesian_site_positions"):
                value = structure.get(field)
                if field in fields and value is not None:
                    attributes[field] = [
                        [coord * _METER_TO_ANGSTROM for coord in row] for row in value
                    ]

            for field in ("species_at_sites", "dimension_types"):
                if field in fields and structure.get(field) is not None:
                    attributes[field] = structure[field]

            if "species" in fields and structure.get("species"):
                attributes["species"] = [
                    {
                        key: sp[key]
                        for key in ("name", "chemical_symbols", "concentration")
                        if key in sp
                    }
                    for sp in structure["species"]
                ]

            if "elements_ratios" in fields:
                # Replaces the indexed ``atomic_fraction`` list, whose order
                # need not match the sorted ``elements``.
                ratios = self.elements_ratios(structure.get("species_at_sites"))
                if ratios is not None:
                    attributes["elements_ratios"] = ratios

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

    # ---- Request handling ----

    def find(
        self,
        request: Request,
        params: EntryListingQueryParams | SingleEntryQueryParams,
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

        docs, total = self.search(
            self.filter_query(params),
            limit=limit,
            offset=offset,
            sort=self.sort(params),
            include=self.backend_fields(fields | {"id"}),
        )
        resources = [self.to_structure(self.flatten(doc)) for doc in docs]
        if resources and fields & self.archive_fields:
            self.add_archive_fields(resources, fields)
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

    def check_query_params(
        self,
        request: Request,
        params: EntryListingQueryParams | SingleEntryQueryParams,
    ) -> None:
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
            if len(param.split("_")) > 2 and self.is_other_provider_field(param):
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

    def check_include(
        self, params: EntryListingQueryParams | SingleEntryQueryParams
    ) -> None:
        """Reject an ``include`` naming no relationship type."""
        for entry_type in filter(None, getattr(params, "include", "").split(",")):
            if entry_type not in RELATIONSHIP_TYPES:
                raise BadRequest(
                    detail=f"'{entry_type}' cannot be identified as a valid "
                    "relationship type. Known relationship types: "
                    f"{sorted(RELATIONSHIP_TYPES)}"
                )

    def requested_fields(
        self, params: EntryListingQueryParams | SingleEntryQueryParams
    ) -> set[str]:
        """The attributes to return: those in ``response_fields``, or all."""
        if not getattr(params, "response_fields", ""):
            return self.attribute_fields
        fields = set(params.response_fields.split(",")) - TOP_LEVEL_FIELDS
        unknown = fields - self.attribute_fields
        if bad := {f for f in unknown if not f.startswith("_")}:
            raise BadRequest(
                detail="Unrecognised OPTIMADE field(s) in requested "
                f"`response_fields`: {bad}."
            )
        if own := {f for f in unknown if not self.is_other_provider_field(f)}:
            warnings.warn(
                "Unrecognised field(s) for this provider requested in "
                f"`response_fields`: {own}.",
                UnknownProviderProperty,
            )
        return fields

    def backend_fields(self, fields: set[str]) -> list[str]:
        """The NOMAD quantities to retrieve for OPTIMADE `fields`."""
        return sorted(filter(None, map(self.backend_field, fields)))

    def filter_query(
        self, params: EntryListingQueryParams | SingleEntryQueryParams
    ) -> dict[str, Any]:
        """The NOMAD query for the request's ``filter``, within
        `filter_locked`."""
        query = {}
        if getattr(params, "filter", ""):
            query = self.transformer_cls(self.filter_field).transform(
                _PARSER.parse(params.filter)
            )
        return self.within_locked(query)

    def within_locked(self, query: dict[str, Any]) -> dict[str, Any]:
        """NOMAD `query` restricted to `filter_locked`."""
        if not self.filter_locked:
            return query
        if not query:
            return dict(self.filter_locked)
        return {"and": [self.filter_locked, query]}

    def sort(
        self, params: EntryListingQueryParams | SingleEntryQueryParams
    ) -> tuple[str, str] | None:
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
        field = spec[0].lstrip("-")
        order = "desc" if spec[0].startswith("-") else "asc"
        if field not in self.attribute_fields | {"id"}:
            detail = f"Unable to sort on unknown field '{field}'"
            if not self.is_other_provider_field(field):
                raise BadRequest(detail=detail)
            warnings.warn(detail, QueryParamNotUsed)
            return None
        backend = self.backend_field(field)
        if backend is None:
            raise NotImplementedError(f"Sorting on {field!r} is not supported.")
        return backend, order

    def page(
        self,
        request: Request,
        params: EntryListingQueryParams | SingleEntryQueryParams,
    ) -> tuple[int, int]:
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
        offset = 0
        if given and given[0] == "page_offset":
            offset = params.page_offset  # type: ignore[union-attr]
        elif given and given[0] == "page_number":
            number = params.page_number  # type: ignore[union-attr]
            if number < 1:
                warnings.warn(
                    f"'page_number' is 1-based, using 'page_number=1' instead of "
                    f"{number}",
                    QueryParamNotUsed,
                )
                number = 1
            offset = (number - 1) * limit
        elif given:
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

    def search(
        self,
        query: dict[str, Any],
        *,
        limit: int,
        offset: int,
        sort: tuple[str, str] | None,
        include: list[str],
    ) -> tuple[list[dict[str, Any]], int | None]:
        """One page of the NOMAD entries matching `query`, with the quantities
        `include`, and how many match in all."""
        pagination: dict[str, Any] = {"page_size": limit, "page_offset": offset}
        if sort:
            pagination["order_by"], pagination["order"] = sort
        response = self.graph_search(
            {
                "owner": "public",
                "query": query,
                "pagination": pagination,
                # NOMAD rejects (422) any name that is not one of its search
                # quantities, so only mapped fields are asked for.
                "required": {"include": include},
            }
        )
        m_response, docs = self.split_search_response(response)
        return docs, m_response.get("pagination", {}).get("total")

    def count(self) -> int:
        """How many NOMAD entries this database serves (``data_available``)."""
        response = self.graph_search(
            {
                "owner": "public",
                "query": self.within_locked({}),
                "pagination": {"page_size": 1},
                "required": {"include": ["entry_id"]},
            }
        )
        m_response, _ = self.split_search_response(response)
        return m_response.get("pagination", {}).get("total", 0)

    def graph_search(self, metadata_query: dict[str, Any]) -> dict[str, Any]:
        """POSTs a `search`-rooted request to NOMAD's Graph API and returns the
        `search` node of the response: a dict mapping matched `entry_id`s to their
        (metadata-only) documents, plus a sibling `m_response` key carrying
        response metadata (including `pagination`)."""
        response = self.session.post(
            f"{self.nomad_api_url}/graph/query",
            json={
                "search": {
                    "m_request": {"query": metadata_query},
                    # Without a request for each matched entry ("*"), NOMAD
                    # returns only `entry_id -> entry_id` strings, not documents.
                    "*": {"m_request": {"directive": "plain"}},
                }
            },
            timeout=30,
        )
        response.raise_for_status()
        return response.json()["search"]

    @staticmethod
    def split_search_response(
        search_response: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """A `graph_search` result's `m_response` metadata (containing
        `pagination`) and its matched entry documents."""
        m_response = search_response.get("m_response", {})
        docs = [doc for key, doc in search_response.items() if key != "m_response"]
        return m_response, docs

    @classmethod
    def flatten(cls, doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
        """Nested dicts as dotted keys (``{"results": {"material": {"elements":
        [...]}}}`` -> ``{"results.material.elements": [...]}``), the shape
        `aliases` name NOMAD quantities in. Lists and scalars are kept as-is."""
        flat: dict[str, Any] = {}
        for key, value in doc.items():
            dotted = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                flat.update(cls.flatten(value, dotted))
            else:
                flat[dotted] = value
        return flat

    def fetch_archives(self, entry_ids: list[str]) -> dict[str, dict[str, Any]]:
        """The ``structure_original`` archive section of each of `entry_ids`
        (empty when an entry has none), in one ``/entries/archive/query``
        call."""
        if not entry_ids:
            return {}
        response = self.session.post(
            f"{self.nomad_api_url}/entries/archive/query",
            json={
                "owner": "public",
                "query": {"entry_id:any": entry_ids},
                "pagination": {"page_size": len(entry_ids)},
                "required": {
                    "results": {
                        "properties": {"structures": {"structure_original": "*"}}
                    }
                },
            },
            timeout=60,
        )
        response.raise_for_status()

        archives: dict[str, dict[str, Any]] = {}
        for item in response.json().get("data", []):
            structure = (
                (item.get("archive") or {})
                .get("results", {})
                .get("properties", {})
                .get("structures", {})
                .get("structure_original", {})
            )
            archives[item["entry_id"]] = structure or {}
        return archives

    # ---- App ----

    def create_app(self, gateway: OptimadeGateway) -> FastAPI:
        """The database's OPTIMADE app, for `gateway` to mount at
        ``gateway.app_path(self)``, so served at ``gateway.base_url`` plus that path, linking back to
        the index and querying the gateway's NOMAD API. Every router gets what it
        reports as arguments: the app has no ``app.state``."""
        base_url = gateway.base_url + gateway.app_path(self)
        provider = self.provider
        links = [gateway.index.root_link]

        self.nomad_api_url = gateway.nomad_api_url
        self.session = requests.Session()
        if gateway.nomad_api_token:
            self.session.headers["Authorization"] = f"Bearer {gateway.nomad_api_token}"

        optimade_tools = (
            "https://github.com/Materials-Consortia/optimade-python-tools/tree/"
            f"v{optimade.__version__}"
        )
        app = FastAPI(
            title=f"OPTIMADE API - {provider.name}",
            description=f"{provider.description}\n\nThis specification is "
            f"generated using [`optimade-python-tools`]({optimade_tools}) "
            f"v{optimade.__version__}.",
            version=optimade.__api_version__,
            docs_url="/docs",
            openapi_url="/openapi.json",
            default_response_class=JSONAPIResponse,
            separate_input_output_schemas=False,
        )

        self.add_exception_handlers(app)

        endpoints = {
            "links": links_router.create_router(links=links, meta=self.meta),
            "references": references.create_router(meta=self.meta),
            "structures": structures.create_router(
                source=self, base_url=base_url, meta=self.meta
            ),
            "info": info.create_router(
                base_url=base_url,
                entry_types=["references", "structures"],
                license=str(AnyHttpUrl(self.license)) if self.license else None,
                meta=self.meta,
            ),
        }

        app.include_router(
            landing.create_router(
                provider=provider,
                implementation=self.implementation,
                base_url=base_url,
                endpoints=list(endpoints),
            )
        )
        app.include_router(versions.router)
        # Each endpoint at the unversioned and the mandatory ``/vMAJOR`` base URL.
        for router in endpoints.values():
            app.include_router(router)
            app.include_router(router, prefix=VERSIONED, include_in_schema=False)
        return app
