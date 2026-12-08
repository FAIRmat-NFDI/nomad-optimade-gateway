"""Filter translation: OPTIMADE fields and ``filter``s -> NOMAD quantities
and queries.

`NomadFilters` holds a database's field mapping (OPTIMADE field -> NOMAD
search quantity) and turns a request's ``filter`` into a NOMAD query, within
the database's `NomadFilters.filter_locked` criteria. The operators are
translated by `NomadFilterTransformer`, from the tree optimade's grammar
(`LarkParser`) parses the ``filter`` into; it resolves each field with
`NomadFilters.filter_field`, as a `FilterField`. The database's own
provider-specific properties are `ProviderProperty`s.
"""

import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pint
from lark import Transformer, v_args
from optimade.exceptions import BadRequest
from optimade.filterparser import LarkParser
from optimade.models import StructureResourceAttributes
from optimade.warnings import UnknownProviderProperty

__all__ = (
    "LENGTH_ALIASES",
    "FilterField",
    "NomadFilterTransformer",
    "NomadFilters",
    "ProviderProperty",
)

LENGTH_ALIASES = {
    "elements": "nelements",
    "elements_ratios": "nelements",
    "cartesian_site_positions": "nsites",
    "fractional_site_positions": "nsites",
    "species_at_sites": "nsites",
}
"""The default `NomadFilters.length_aliases`."""

_PARSER = LarkParser()
"""optimade's filter grammar (its default version), shared by all databases."""

RELATIONSHIP_TYPES = frozenset({"references", "structures", "files"})
"""Entry types a filter may name to filter on relationships (unsupported)."""

_UNITS = pint.UnitRegistry()


@dataclass(frozen=True)
class ProviderProperty:
    """A NOMAD search quantity served as the provider-specific property
    ``_<prefix>_<name>``, and described in ``/info/structures``."""

    name: str
    """The property's name without the prefix, e.g. ``"band_gap"``."""

    nomad_path: str
    """The NOMAD search quantity, e.g.
    ``"results.properties.electronic.band_gap.value"``."""

    type: str
    """The OPTIMADE data type: ``"string"``, ``"integer"``, ``"float"``,
    ``"boolean"``, ``"timestamp"`` or ``"list"``."""

    description: str
    """The description ``/info/structures`` gives."""

    unit: str | None = None
    """The unit of the served values, as `pint` reads it, e.g. ``"eV"``.
    NOMAD keeps the value in the corresponding SI unit: served values and
    filter values are converted."""

    records: str | None = None
    """The repeating NOMAD section `nomad_path` lies in, if any, e.g.
    ``"results.properties.electronic.band_gap"``. The property is then a
    list with one item per section; properties of the same section share
    their order."""

    sortable: bool = False
    """Whether NOMAD can order a search by `nomad_path`."""

    unknown_values: tuple[str, ...] = ()
    """Values NOMAD stores where it has determined nothing, e.g.
    ``"unavailable"``; each is served as null. Filters and sorting still see
    NOMAD's value."""

    @property
    def si_factor(self) -> float:
        """The factor between a served value and NOMAD's SI value (served *
        factor = NOMAD's): ``1.602176634e-19`` for a property in eV, ``1.0``
        for one without a unit."""
        if self.unit is None:
            return 1.0
        return _UNITS.Quantity(1, self.unit).to_base_units().magnitude

    def describe(self) -> dict[str, Any]:
        """The property's description in ``/info/structures``."""
        described: dict[str, Any] = {
            "description": self.description,
            "type": self.type,
            "sortable": self.sortable,
        }
        if self.unit is not None:
            described["unit"] = self.unit
        return described


@dataclass(frozen=True)
class FilterField:
    """An OPTIMADE field as a filter uses it."""

    name: str
    """The OPTIMADE field name, e.g. ``nelements``."""

    backend: str | None = None
    """The NOMAD quantity filtered on, or None if the field cannot be."""

    length_backend: str | None = None
    """The NOMAD quantity ``LENGTH <field>`` filters on, if any."""

    unknown: bool = False
    """Another provider's field: per the specification, comparisons on it
    match nothing."""

    si_factor: float = 1.0
    """The factor that turns a filter value into the SI value NOMAD searches
    on (see `ProviderProperty.si_factor`)."""

    def to_backend(self, value: Any) -> Any:
        """A filter value on the field, in the unit NOMAD searches on."""
        if self.si_factor == 1.0 or isinstance(value, (bool, str)):
            return value
        return value * self.si_factor


class NomadFilterTransformer(Transformer):
    """Transforms OPTIMADE filter parse trees into NOMAD's own native search
    criteria dict (as accepted by `Metadata.query` / `/api/v1/entries/query` and,
    through it, the Graph API's `search` node).

    NOMAD's query dict uses plain field names (optionally suffixed
    `:qualifier`, one of `lt`/`lte`/`gt`/`gte`/`all`/`any`/`none`) mapped to
    values, plus `and`/`or`/`not` keys for boolean composition. A bare list
    value with no qualifier is treated as `all` (all values must match) by
    NOMAD's own query validation, which gives OPTIMADE's `HAS ALL` semantics.

    Some OPTIMADE operators have no equivalent in this query format, since it
    is a public, validated search API rather than raw Elasticsearch access:
    `IS KNOWN`/`IS UNKNOWN`, `CONTAINS`/`STARTS`/`ENDS`, `HAS ONLY`, zipped
    (correlated) list queries, booleans and property-to-property comparisons
    all raise `NotImplementedError`.

    Subclass it (see `NomadFilters.transformer_cls`) to translate operators
    differently.
    """

    operator_map = {
        "<": "lt",
        "<=": "lte",
        ">": "gt",
        ">=": "gte",
    }
    """OPTIMADE comparison operators -> NOMAD query qualifiers."""

    reversed_operator_map = {
        ">": "<",
        ">=": "<=",
        "<": ">",
        "<=": ">=",
        "=": "=",
        "!=": "!=",
    }
    """Each operator's syntactic inverse: ``3 < A`` is ``A > 3``."""

    # `structure_features` is served as a constant empty list (no NOMAD
    # equivalent exists; NOMAD's own embedded implementation also hardcodes
    # `[]`). Filters on it are translated consistently with that constant:
    # criteria that an empty list satisfies match everything, the rest match
    # nothing. Both constants are always-valid indexed criteria, so they
    # compose safely inside `and`/`or`/`not`. The bound is -1 rather than 0
    # because NOMAD's `Range` validation rejects falsy boundary values
    # ("At least one range boundary must be defined" for a legitimate 0 -
    # `any([lt, lte, gt, gte])` in nomad/app/v1/models/models.py).
    MATCH_ALL = {"results.material.n_elements:gte": -1}
    MATCH_NONE = {"results.material.n_elements:lt": -1}

    def __init__(self, resolve: Callable[[str], FilterField]):
        """`resolve`: the `FilterField` of an OPTIMADE field name; raises
        `BadRequest` for a name that is not a known field."""
        super().__init__()
        self.resolve = resolve

    # ---- Query building ----

    def _query_op(self, field: FilterField, op: str, value: Any) -> dict[str, Any]:
        """A single-criterion NOMAD query: `field` `op` `value`."""
        if isinstance(value, FilterField):
            raise NotImplementedError("Comparing two properties is not supported.")
        if field.name == "structure_features":
            # An empty list never equals or compares to a scalar value.
            return dict(self.MATCH_ALL if op == "!=" else self.MATCH_NONE)
        if field.unknown:
            return dict(self.MATCH_NONE)
        if field.backend is None:
            raise NotImplementedError(f"Filtering on {field.name!r} is not supported.")

        value = field.to_backend(value)
        qualifier = self.operator_map.get(op)
        if qualifier:
            if value == 0 and not isinstance(value, bool):
                # NOMAD's `Range` validation takes a numeric 0 for "no bound"
                # (fixed in nomad-FAIR 7f528461, not deployed yet); the
                # string passes it and Elasticsearch reads it as a number.
                value = "0"
            return {f"{field.backend}:{qualifier}": value}
        if op == "=":
            return {field.backend: value}
        if op == "!=":
            return {"not": {field.backend: value}}
        raise NotImplementedError(f"Unsupported operator {op!r}.")

    def _has_query_op(
        self, field: FilterField, op: str, values: list[tuple[str, Any]]
    ) -> dict[str, Any]:
        """A NOMAD query for `HAS` / `HAS ALL` / `HAS ANY` / `HAS ONLY`."""
        if field.name == "structure_features":
            # The constant empty list contains nothing.
            return dict(self.MATCH_NONE)
        if field.unknown:
            return dict(self.MATCH_NONE)

        if op == "HAS":
            if len(values) != 1:
                raise NotImplementedError(
                    "HAS with multiple comma-separated values is not supported."
                )
            has_op, value = values[0]
            return self._query_op(field, has_op, value)

        if op in ("HAS ALL", "HAS ANY"):
            if any(has_op != "=" for has_op, _ in values):
                raise NotImplementedError(
                    f"{op} does not support comparison operators on individual values."
                )
            if field.backend is None:
                raise NotImplementedError(
                    f"Filtering on {field.name!r} is not supported."
                )
            plain_values = [field.to_backend(value) for _, value in values]
            if op == "HAS ALL":
                # A bare list with no qualifier is treated as `all` by NOMAD's
                # own query validation (`_validate_criteria_value`).
                return {field.backend: plain_values}
            return {f"{field.backend}:any": plain_values}

        if op == "HAS ONLY":
            raise NotImplementedError(
                "HAS ONLY queries are not supported by the NOMAD backend."
            )
        raise NotImplementedError(f"Unrecognised operation {op!r}.")

    # ---- Grammar rules ----

    def __default__(self, data: Any, children: Any, meta: Any) -> Any:
        """Rules that only replace one symbol with another."""
        return children[0]

    def filter(self, args: list) -> Any:
        """filter: expression*"""
        return args[0] if args else {}

    def expression(self, args: list) -> Any:
        """expression: expression_clause ( OR expression_clause )*"""
        if len(args) == 1:
            return args[0]
        return {"or": list(args)}

    def expression_clause(self, args: list) -> Any:
        """expression_clause: expression_phrase ( AND expression_phrase )*

        Always builds an explicit `{"and": [...]}` list, rather than merging
        criteria dicts, to avoid silently dropping a criterion when the same
        field appears more than once (e.g. two separate `HAS` clauses).
        """
        if len(args) == 1:
            return args[0]
        return {"and": list(args)}

    def expression_phrase(self, args: list) -> Any:
        """expression_phrase: [ NOT ] ( comparison | "(" expression ")" )"""
        if args[0] == "NOT":
            return {"not": args[1]}
        return args[0]

    def property(self, args: list) -> FilterField:
        """property: IDENTIFIER ( "." NESTED_IDENTIFIER )*"""
        name = str(args[0])
        if name in RELATIONSHIP_TYPES:
            raise NotImplementedError(
                f"Unable to filter on relationships with type {name!r}"
            )
        return self.resolve(name)

    @v_args(inline=True)
    def string(self, string):
        """string: ESCAPED_STRING"""
        return string.strip('"')

    @v_args(inline=True)
    def signed_int(self, number):
        """signed_int: SIGNED_INT"""
        return int(number)

    @v_args(inline=True)
    def number(self, number):
        """number: SIGNED_INT | SIGNED_FLOAT"""
        return int(number) if number.type == "SIGNED_INT" else float(number)

    def bool(self, args: list):
        """bool: ( "TRUE" | "FALSE" )"""
        raise NotImplementedError(
            "Comparisons with TRUE and FALSE are not supported: the parse tree "
            "of optimade's filter grammar does not keep which of the two was given."
        )

    @v_args(inline=True)
    def not_implemented_string(self, value):
        """not_implemented_string: string"""
        raise NotImplementedError("Comparing strings is not yet implemented.")

    @v_args(inline=True)
    def property_first_comparison(self, field: FilterField, query) -> Any:
        """property_first_comparison: property ( value_op_rhs | known_op_rhs |
        fuzzy_string_op_rhs | set_op_rhs | set_zip_op_rhs | length_op_rhs )
        """
        return query(field)

    @v_args(inline=True)
    def constant_first_comparison(self, value: Any, op: str, field) -> Any:
        """constant_first_comparison: constant OPERATOR ( non_string_value |
        not_implemented_string )
        """
        if not isinstance(field, FilterField):
            raise NotImplementedError("Comparing two constants is not supported.")
        return self._query_op(field, self.reversed_operator_map[str(op)], value)

    @v_args(inline=True)
    def value_op_rhs(self, op: str, value: Any):
        """value_op_rhs: OPERATOR value"""
        return lambda field: self._query_op(field, str(op), value)

    def length_op_rhs(self, args: list):
        """length_op_rhs: LENGTH [ OPERATOR ] signed_int"""
        value = args[-1]
        op = str(args[1]) if len(args) == 3 else "="

        def query(field: FilterField):
            if field.name == "structure_features":
                # Evaluate the predicate against the constant length 0.
                predicates = {
                    "=": 0 == value,
                    "!=": 0 != value,
                    "<": 0 < value,
                    "<=": 0 <= value,
                    ">": 0 > value,
                    ">=": 0 >= value,
                }
                return dict(self.MATCH_ALL if predicates[op] else self.MATCH_NONE)
            if field.unknown:
                return dict(self.MATCH_NONE)
            if field.length_backend is None:
                raise NotImplementedError(f"LENGTH is not supported for {field.name!r}")
            length = FilterField(f"LENGTH {field.name}", backend=field.length_backend)
            return self._query_op(length, op, value)

        return query

    @v_args(inline=True)
    def known_op_rhs(self, _is, value):
        """known_op_rhs: IS ( KNOWN | UNKNOWN )"""
        raise NotImplementedError(
            "IS KNOWN / IS UNKNOWN are not supported by the NOMAD backend: "
            "NOMAD's public search API exposes no exists-style query criterion."
        )

    def fuzzy_string_op_rhs(self, args: list):
        """fuzzy_string_op_rhs: CONTAINS value | STARTS [ WITH ] value | ENDS [ WITH ] value"""
        raise NotImplementedError(
            "CONTAINS/STARTS/ENDS are not supported by the NOMAD backend: "
            "NOMAD's public search API exposes no substring/prefix/suffix query "
            "criterion."
        )

    def set_op_rhs(self, args: list):
        """set_op_rhs: HAS ( [ OPERATOR ] value | ANY value_list | ALL value_list | ONLY value_list )"""
        values = args[-1]
        if isinstance(values, list):
            # ALL/ANY/ONLY keyword form: args = [HAS, <keyword>, value_list]
            set_op = f"HAS {args[1]}"
        else:
            # Single-value form, with an optional comparison operator:
            # args = [HAS, value] or [HAS, <operator>, value]
            op = str(args[1]) if len(args) == 3 else "="
            values = [(op, values)]
            set_op = "HAS"
        return lambda field: self._has_query_op(field, set_op, values)

    def value_list(self, args: list) -> list[tuple[str, Any]]:
        """value_list: [ OPERATOR ] value ( "," [ OPERATOR ] value )*"""
        result = []
        op = "="
        for arg in args:
            if arg in ("<", "<=", ">", ">=", "!=", "="):
                op = str(arg)
            else:
                result.append((op, arg))
                op = "="
        return result

    def _zipped(self, args: list):
        raise NotImplementedError(
            "Correlated (zipped) list queries are not supported by the NOMAD backend."
        )

    set_zip_op_rhs = property_zip_addon = value_zip = value_zip_list = _zipped


@dataclass(kw_only=True, eq=False)
class NomadFilters:
    """A database's field mapping, and the translation of its filters into
    NOMAD queries.

    Create one per database with its mapping (the fields below); subclass it
    to map fields (`filter_field`) or operators (`transformer_cls`)
    differently. Its `prefix` is set by the `gateway.nomad.NomadApp` it
    belongs to, from the app's provider.
    """

    aliases: dict[str, str] = field(default_factory=dict)
    """OPTIMADE field -> NOMAD search quantity. A field without one can be
    neither filtered nor sorted on, and is only returned if the query sets it
    otherwise (see `gateway.nomad.NomadAdapter.add_archive_fields`)."""

    length_aliases: dict[str, str] = field(default_factory=lambda: dict(LENGTH_ALIASES))
    """OPTIMADE list field -> the OPTIMADE field holding its length, which
    ``LENGTH <field>`` filters on."""

    provider_fields: list[ProviderProperty] = field(default_factory=list)
    """NOMAD search quantities served, filtered on and described in
    ``/info/structures`` as provider-specific properties,
    ``_<prefix>_<name>``."""

    filter_locked: dict[str, Any] | None = None
    """NOMAD query criteria AND-ed with every request's filter."""

    transformer_cls: type[NomadFilterTransformer] = NomadFilterTransformer
    """Translates a parsed filter into a NOMAD query, resolving fields with
    `filter_field`."""

    # ---- Set by the app ----

    prefix: str = field(init=False, repr=False)
    """The provider prefix of the provider-specific fields (set by
    `gateway.nomad.NomadApp`, from its provider)."""

    # ---- Field mapping ----

    @property
    def provider_properties(self) -> dict[str, ProviderProperty]:
        """The provider fields by OPTIMADE name, ``_<prefix>_<name>``."""
        return {f"_{self.prefix}_{p.name}": p for p in self.provider_fields}

    @property
    def field_map(self) -> dict[str, str]:
        """OPTIMADE field -> NOMAD quantity, for every field that has one:
        the provider fields, then `aliases` (which win)."""
        return {
            name: p.nomad_path for name, p in self.provider_properties.items()
        } | self.aliases

    @property
    def attribute_fields(self) -> set[str]:
        """Every OPTIMADE attribute a structure has: the standard ones and the
        provider fields."""
        return set(StructureResourceAttributes.model_fields) | set(
            self.provider_properties
        )

    def backend_field(self, name: str) -> str | None:
        """The NOMAD quantity of OPTIMADE field `name` (a dotted subfield keeps
        its tail), or None if it has none."""
        head, _, tail = name.partition(".")
        backend = self.field_map.get(head)
        if backend is None:
            return None
        return f"{backend}.{tail}" if tail else backend

    def backend_fields(self, names: set[str]) -> list[str]:
        """The NOMAD quantities of the OPTIMADE fields `names` that have one."""
        return sorted(filter(None, map(self.backend_field, names)))

    def is_other_provider_field(self, name: str) -> bool:
        """Whether `name` is another provider's field (``_<prefix>_...``, not
        this database's prefix)."""
        return name.startswith("_") and not name.startswith(f"_{self.prefix}_")

    # ---- Filters ----

    def filter_field(self, name: str) -> FilterField:
        """How a filter uses OPTIMADE field `name`: the NOMAD quantities it
        and its length filter on. Raises `BadRequest` for an unknown field."""
        if name == "id" or name in self.attribute_fields:
            length = self.length_aliases.get(name)
            prop = self.provider_properties.get(name)
            return FilterField(
                name,
                backend=self.backend_field(name),
                length_backend=self.backend_field(length) if length else None,
                si_factor=prop.si_factor if prop else 1.0,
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

    def to_query(self, filter: str | None) -> dict[str, Any]:
        """The NOMAD query for OPTIMADE `filter` (everything if None), within
        `filter_locked`."""
        query = {}
        if filter:
            query = self.transformer_cls(self.filter_field).transform(
                _PARSER.parse(filter)
            )
        if not self.filter_locked:
            return query
        if not query:
            return dict(self.filter_locked)
        return {"and": [self.filter_locked, query]}
