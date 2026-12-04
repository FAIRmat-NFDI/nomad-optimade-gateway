# nomad-optimade-gateway

An [OPTIMADE](https://www.optimade.org/) API in front of
[NOMAD](https://nomad-lab.eu). It translates OPTIMADE requests into queries
against NOMAD's own API, so NOMAD needs no OPTIMADE index of its own.

## Running

```sh
uv run fastapi dev --port 5000
```

All settings are in `app/main.py`; none are read from the environment or
config files. `base_url` must be right: the URLs each database advertises are built from it.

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
app/                    the deployment
  main.py               default settings; registers the databases with the
                        gateway
  apps/
    calculations.py, mofs.py
                        one OptimadeAppSpec per database
src/gateway/            the installable package
  gateway.py            OptimadeGateway: collects the databases, then builds
                        the app serving them and the index linking to them;
                        ServerConfig, what optimade reads per mounted app
  apps.py               OptimadeAppSpec and the database app factory
  index.py              the index meta-database app
  routers/              landing page, /info (only the served entry types),
                        static /links and /references
  utils/
    filtertransformers.py
                        OPTIMADE filter -> NOMAD query
    nomad_graph.py
                        runs queries against NOMAD's Graph API
```

`structures` uses optimade's own router, and all databases share the filter
parser, the transformer and the NOMAD collection. `links` (fixed at start-up)
and `references` (always empty, as NOMAD has none) are static: the gateway's
own routers serve them and ignore query parameters such as `filter`.

Each database's `OptimadeAppSpec` sets what differs between databases: the
OPTIMADE -> NOMAD field `aliases`, and a `filter_locked` NOMAD query that is
AND-ed with every request (for example, only entries with a topology labelled
`MOF`).

### Adding a database

1. Create `app/apps/<name>.py` defining `SPEC = OptimadeAppSpec(...)`.
2. Register it in `app/main.py`: `gateway.register(<name>.SPEC)`. It is mounted
   at `/<name>/` and the index links to it automatically.
