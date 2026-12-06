"""OPTIMADE filter parse trees -> NOMAD's native search query.

`NomadFilterTransformer` turns the tree optimade's grammar (`LarkParser`)
parses a ``filter`` into into a NOMAD query dict. It knows the operators; how
an OPTIMADE field maps to a NOMAD quantity comes from the `resolve` callable
it is given (e.g. `gateway.nomadapp.NomadApp.filter_field`), as `FilterField`s.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from lark import Transformer, v_args

__all__ = ("FilterField", "NomadFilterTransformer")

RELATIONSHIP_TYPES = frozenset({"references", "structures", "files"})
"""Entry types a filter may name to filter on relationships (unsupported)."""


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

    Subclass it (see `gateway.nomadapp.NomadApp.transformer_cls`) to translate
    operators differently.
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

        qualifier = self.operator_map.get(op)
        if qualifier:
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
            plain_values = [value for _, value in values]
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
        raise NotImplementedError("Boolean values are not supported.")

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
