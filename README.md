# nomad-optimade-gateway

An [OPTIMADE](https://www.optimade.org/) API in front of
[NOMAD](https://nomad-lab.eu). It translates OPTIMADE requests into queries
against NOMAD's own API, so NOMAD needs no OPTIMADE index of its own.

## Running

```sh
OPTIMADE_CONFIG_FILE=optimade_config.json uv run fastapi dev --port 5000
```

Settings come from `optimade_config.json` and `OPTIMADE_*` environment
variables. `base_url` must be set: the URLs each database advertises are built
from it.

## Endpoints

The gateway serves several OPTIMADE databases, each a separate FastAPI app
registered with the gateway in `app/main.py`; the index links to all of them:

| Path              | Content                                       |
| ----------------- | --------------------------------------------- |
| `/calculations/`  | NOMAD entries with a simulation program name  |
| `/mofs/`          | metal-organic frameworks                      |
| `/index/`         | index meta-database linking to the above      |

Each app serves `/v1/info`, `/v1/links` and its entry endpoints, with API
docs at `<path>/v1/extensions/docs`.

## Layout

```
app/
  main.py               registers the databases with the gateway
  gateway.py            OptimadeGateway: mounts the databases and builds the
                        index linking to them
  config.py             ServerConfig, with the NOMAD settings added
  apps/
    base.py             OptimadeAppSpec and the app factories
    calculations/, mofs/  one OptimadeAppSpec per database
  utils/
    filtertransformers/nomad_graph.py
                        OPTIMADE filter -> NOMAD query
    entry_collections/nomad_graph.py
                        runs queries against NOMAD's Graph API
    entry_collections/in_memory.py
                        small in-memory collections (links, references)
```

All endpoints use optimade's own routers, and all databases share the filter
parser, the transformer and the NOMAD collection. `links` and `references` are
small in-memory collections filled at start-up
(`app/utils/entry_collections/in_memory.py`).

Each database's `OptimadeAppSpec` sets what differs between databases: the
OPTIMADE -> NOMAD field `aliases`, and a `filter_locked` NOMAD query that is
AND-ed with every request (for example, only entries with a topology labelled
`MOF`).

### Adding a database

1. Create `app/apps/<name>/__init__.py` defining `SPEC = OptimadeAppSpec(...)`
   and `app = create_database_app(SPEC, CONFIG)`.
2. Mount it in `app/main.py`: `app.mount("/<name>", <name>.app)`.
3. Add its spec to `DATABASES` in `app/apps/index/__init__.py` so the index
   links to it.
