# nomad-optimade-gateway

An [OPTIMADE](https://www.optimade.org/) API in front of
[NOMAD](https://nomad-lab.eu). It translates OPTIMADE requests into queries
against NOMAD's own API, so NOMAD needs no OPTIMADE index of its own.

## Running

```sh
uv run fastapi dev --port 5000
```

All settings are in `app/main.py`. Only the ones that differ per deployment
are read from the environment:

| Variable            | Meaning                                                    |
| ------------------- | ---------------------------------------------------------- |
| `GATEWAY_BASE_URL` | public URL of the gateway, without a trailing slash (default `http://localhost:5000`; `http://localhost:8000` in the Docker image) |
| `NOMAD_API_TOKEN`   | optional bearer token for the NOMAD API                    |

`GATEWAY_BASE_URL` must be right: every URL the gateway advertises is built
from it.

### Kubernetes

The Helm chart in `charts/nomad-optimade-gateway` deploys the Docker image.
With an ingress, the public URL is derived from its first host and path:

```sh
helm install optimade charts/nomad-optimade-gateway \
  --set ingress.enabled=true \
  --set 'ingress.hosts[0].host=optimade.example.org' \
  --set 'ingress.hosts[0].paths[0].path=/' \
  --set 'ingress.hosts[0].paths[0].pathType=Prefix'
```

Without one, set `gateway.baseUrl`. The gateway is served at the path of its
public URL: with `GATEWAY_BASE_URL=https://example.org/optimade` it answers at
`/optimade/...`, so the ingress only routes `/optimade` to it and forwards
requests unchanged (no rewrite, no `--root-path`). The same works locally:
`GATEWAY_BASE_URL=http://localhost:5000/optimade uv run fastapi dev --port 5000`
serves it at `http://localhost:5000/optimade`. The
NOMAD API token comes from `nomadApi.token` or an existing Secret
(`nomadApi.existingSecret`). See `values.yaml` for the rest.

## Endpoints

The gateway serves several OPTIMADE databases, each a separate FastAPI app
registered with the gateway in `app/main.py`; the index links to all of them:

| Path                  | Content                                       |
| --------------------- | --------------------------------------------- |
| `/app/calculations/`  | NOMAD entries with a simulation program name  |
| `/app/mofs/`          | metal-organic frameworks                      |
| `/`                   | index meta-database linking to the above      |

Each app serves `/v1/info`, `/v1/links` and its entry endpoints, with API
docs at `<path>/docs`.

## Layout

```
app/                    the deployment
  main.py               default settings; registers the databases with the
                        gateway
  apps/
    calculations.py, mofs.py
                        one NomadApp instance (`app`) per database
src/gateway/            the installable package
  main.py               OptimadeGateway: collects the databases, then links
                        them and the index together in one app
  base.py               OptimadeApp: what the index and the databases share
                        (the meta of their responses, error responses)
  index.py              IndexApp: the index meta-database (/info, /links,
                        landing page)
  nomad/                a NOMAD database, in three parts:
    filters.py          NomadFilters: field mapping, OPTIMADE filter ->
                        NOMAD query
    adapter.py          NomadAdapter: queries NOMAD, NOMAD documents ->
                        OPTIMADE structures
    app.py              NomadApp: the database's routers and endpoints
    trajectories.py     NomadTrajectoryAdapter: an entry's systems as the
                        frames of an OPTIMADE trajectory
  models.py             the trajectories entry type, which optimade has no
                        model for
  slices.py             the dimension_slices query parameter
  routers/              landing page, /info (only the served entry types),
                        structures, trajectories, static /links and
                        /references
```

All databases share the routers, optimade's filter grammar and the filter
transformer. The databases use only optimade's models (plus its grammar,
exceptions and query-parameter models): not its resource mappers or entry
collections. `links` (fixed at start-up)
and `references` (always empty, as NOMAD has none) are static: the gateway's
own routers serve them (a `filter` on `links` gets 501).

Each database is a `NomadApp` instance, made of three parts, each created
with the settings that differ between databases:

- `NomadApp`: its `name` and `provider`, and its `adapter`;
- `NomadAdapter`: page limits, and its `filters`;
- `NomadFilters`: the OPTIMADE -> NOMAD field `aliases`, provider fields, and
  a `filter_locked` NOMAD query that is AND-ed with every request (for
  example, only entries with a topology labelled `MOF`).

A database given a `trajectories` adapter (a `NomadTrajectoryAdapter` with
`NomadTrajectoryFilters`) also serves `trajectories`: the same NOMAD entries,
restricted by its own `filter_locked`, with the systems an entry stores as
frames. A trajectory has the `id` of the structure of the same entry, and its
`reference_frames` names the frame that structure holds. The per-frame
properties (`cartesian_site_positions`, `lattice_vectors`, `species_at_sites`
and others) are returned only when named in `response_fields`; on a single
trajectory, `dimension_slices` cuts them along any of their dimensions, for
example
`/v1/trajectories/<id>?response_fields=cartesian_site_positions&dimension_slices=dim_frames[:99:10],dim_sites[30:70:]`.

To customise more, subclass the part that does it and override its methods:
`NomadFilters.filter_field` (OPTIMADE field -> NOMAD quantity in filters) or
`NomadFilters.transformer_cls` (filter operators -> NOMAD query);
`NomadAdapter.to_structure` and `add_archive_fields` (NOMAD document -> OPTIMADE
structure), or `NomadAdapter.find` and the steps it calls; `NomadApp.create_app`
(the endpoints).

The gateway mounts any `App` (a `name`, a `provider` and a
`create_app(gateway)` method). `create_app` takes what it needs from the
gateway: where the app is served, the link back to the index and the NOMAD API
settings, which are set once on the gateway and shared by all databases.

### Adding a database

1. Create `app/apps/<name>.py` defining `app = NomadApp(...)` with its `name`,
   `provider`, `adapter` and `filters` (see `app/apps/mofs.py`).
2. Register it in `app/main.py`: `gateway.register(<name>.app)`.
   It is mounted at `/app/<name>/` and the index links to it automatically.
