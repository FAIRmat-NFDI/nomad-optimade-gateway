"""An `EntryCollection` holding a few entries in a Python list.

Used for the gateway's small, fixed collections (`links`, `references`), so
that optimade's own routers can serve them without a database. OPTIMADE
filters are compiled by optimade's `MongoTransformer` into a MongoDB-style
query dict, which `_matches` evaluates directly in Python.
"""

import copy
import operator
import re
from collections.abc import Callable, Iterable
from typing import Any

from optimade.filtertransformers.mongo import MongoTransformer
from optimade.models import EntryResource
from optimade.server.config import ServerConfig
from optimade.server.entry_collections import EntryCollection, PaginationMechanism
from optimade.server.mappers import BaseResourceMapper

__all__ = ("InMemoryCollection",)

_MISSING = object()


def _get(doc: dict[str, Any], path: str) -> Any:
    """The value at a dotted `path` in `doc`, or `_MISSING`.

    Follows MongoDB's path rules: on a list, a numeric key is an index
    (``elements.0``) and any other key is applied to each object in it, the
    results being collected into one list (``authors.name``).
    """
    return _resolve(doc, path.split("."))


def _resolve(value: Any, keys: list[str]) -> Any:
    if not keys:
        return value
    key, rest = keys[0], keys[1:]
    if isinstance(value, dict):
        return _resolve(value[key], rest) if key in value else _MISSING
    if isinstance(value, list):
        if key.isdigit():
            index = int(key)
            return _resolve(value[index], rest) if index < len(value) else _MISSING
        found = [
            v
            for v in (_resolve(e, keys) for e in value if isinstance(e, dict))
            if v is not _MISSING
        ]
        if not found:
            return _MISSING
        return [x for v in found for x in (v if isinstance(v, list) else [v])]
    return _MISSING


def _equals(value: Any, target: Any) -> bool:
    # As in MongoDB, a list field matches if it equals or contains the target.
    if value is _MISSING:
        return target is None
    return value == target or (isinstance(value, list) and target in value)


def _compare(op: Callable[[Any, Any], bool]) -> Callable[[Any, Any], bool]:
    def check(value: Any, target: Any) -> bool:
        candidates = value if isinstance(value, list) else [value]
        for candidate in candidates:
            try:
                if candidate is not _MISSING and op(candidate, target):
                    return True
            except TypeError:  # e.g. comparing a str with an int
                pass
        return False

    return check


def _regex(value: Any, pattern: str) -> bool:
    candidates = value if isinstance(value, list) else [value]
    return any(
        isinstance(candidate, str) and re.search(pattern, candidate)
        for candidate in candidates
    )


def _elem_match(value: Any, condition: dict[str, Any]) -> bool:
    if not isinstance(value, list):
        return False
    return any(
        _matches(element, condition)
        if isinstance(element, dict) and not _is_operator_dict(condition)
        else _check_field(element, condition)
        for element in value
    )


_OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "$eq": _equals,
    "$ne": lambda value, target: not _equals(value, target),
    "$lt": _compare(operator.lt),
    "$lte": _compare(operator.le),
    "$gt": _compare(operator.gt),
    "$gte": _compare(operator.ge),
    "$in": lambda value, targets: any(_equals(value, t) for t in targets),
    "$nin": lambda value, targets: not any(_equals(value, t) for t in targets),
    "$all": lambda value, targets: (
        isinstance(value, list) and all(t in value for t in targets)
    ),
    "$size": lambda value, size: isinstance(value, list) and len(value) == size,
    "$exists": lambda value, exists: (value is not _MISSING) == bool(exists),
    "$regex": _regex,
    "$elemMatch": _elem_match,
    "$not": lambda value, condition: not _check_field(value, condition),
}


def _is_operator_dict(condition: Any) -> bool:
    return isinstance(condition, dict) and all(k.startswith("$") for k in condition)


def _check_field(value: Any, condition: Any) -> bool:
    """Whether a field `value` satisfies `condition` (operators or a literal)."""
    if not _is_operator_dict(condition):
        return _equals(value, condition)
    for op, target in condition.items():
        if op == "$options":  # flags for `$regex`, never set by the transformer
            continue
        if op not in _OPERATORS:
            raise NotImplementedError(f"Query operator {op!r} is not supported.")
        if not _OPERATORS[op](value, target):
            return False
    return True


def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
    """Whether `doc` matches a MongoDB-style `query` dict."""
    for key, condition in query.items():
        if key == "$and":
            if not all(_matches(doc, q) for q in condition):
                return False
        elif key == "$or":
            if not any(_matches(doc, q) for q in condition):
                return False
        elif key == "$nor":
            if any(_matches(doc, q) for q in condition):
                return False
        elif key.startswith("$"):
            raise NotImplementedError(f"Query operator {key!r} is not supported.")
        elif not _check_field(_get(doc, key), condition):
            return False
    return True


class InMemoryCollection(EntryCollection):
    """A read-mostly collection of entries kept in memory, in their backend
    (database) form, i.e. the flat form the resource mapper reads back.
    """

    pagination_mechanism = PaginationMechanism("page_offset")

    def __init__(
        self,
        resource_cls: type[EntryResource],
        resource_mapper: BaseResourceMapper,
        config: ServerConfig,
        docs: Iterable[dict[str, Any]] = (),
    ):
        super().__init__(
            resource_cls=resource_cls,
            resource_mapper=resource_mapper,
            transformer=MongoTransformer(mapper=resource_mapper),
            config=config,
        )
        self._docs: list[dict[str, Any]] = []
        self.insert(list(docs))

    def __len__(self) -> int:
        return len(self._docs)

    def insert(self, data: list[EntryResource | dict]) -> None:
        self._docs.extend(
            doc.model_dump() if isinstance(doc, EntryResource) else copy.deepcopy(doc)
            for doc in data
        )

    def count(self, **kwargs: Any) -> int:
        return len(self._find(kwargs.get("filter") or {}))

    def _find(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        return [doc for doc in self._docs if _matches(doc, query)]

    def _run_db_query(
        self, criteria: dict[str, Any], single_entry: bool = False
    ) -> tuple[list[dict[str, Any]], int | None, bool]:
        results = self._find(criteria.get("filter") or {})

        # Stable sorts applied last-key-first give a multi-key sort; missing
        # values sort first, as in MongoDB.
        for field, direction in reversed(list(criteria.get("sort") or [])):
            results.sort(
                key=lambda doc: (
                    (0, "") if (v := _get(doc, field)) in (_MISSING, None) else (1, v)
                ),
                reverse=direction == -1,
            )

        data_returned = len(results)
        skip = criteria.get("skip") or 0
        limit = criteria.get("limit") or self.config.page_limit
        page = results[skip : skip + limit]
        more_data_available = not single_entry and skip + len(page) < data_returned

        # `find()` trims each document to the requested fields itself.
        return [copy.deepcopy(doc) for doc in page], data_returned, more_data_available
