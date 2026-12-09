"""NOMAD databases, served as OPTIMADE structures.

A database is three objects, one per module, each holding the settings of
its part:

* `NomadFilters` (``filters``): the field mapping (OPTIMADE field -> NOMAD
  quantity), and the translation of ``filter``s into NOMAD queries;
* `NomadAdapter` (``adapter``): runs a request's query against NOMAD and turns
  the results into OPTIMADE structures; it holds the `NomadFilters`;
* `NomadApp` (``app``): the database's OPTIMADE endpoints, for the gateway to
  mount; it holds the `NomadAdapter`.

    NomadApp(
        name="mofs",
        provider=Provider(...),
        adapter=NomadAdapter(
            page_limit=10,
            filters=NomadFilters(aliases={...}, filter_locked={...}),
        ),
    )

To change how a database behaves, subclass the part that does it and create
the database with the subclass.

The databases use only optimade's models (plus its filter grammar,
exceptions and query-parameter models), not its mappers or entry collections.
"""

from gateway.nomad.adapter import NomadAdapter
from gateway.nomad.app import NomadApp
from gateway.nomad.filters import FilterField, NomadFilters, NomadFilterTransformer
from gateway.nomad.trajectories import NomadTrajectoryAdapter, NomadTrajectoryFilters

__all__ = (
    "FilterField",
    "NomadApp",
    "NomadFilterTransformer",
    "NomadFilters",
    "NomadAdapter",
    "NomadTrajectoryAdapter",
    "NomadTrajectoryFilters",
)
