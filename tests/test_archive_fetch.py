"""Structures from the atoms of one of the entry's systems, fetched from
NOMAD's Graph API by entry id."""

from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient
from optimade.models import Provider

from app.apps import calculations
from gateway.index import IndexApp
from gateway.main import OptimadeGateway

FIELDS = "lattice_vectors,cartesian_site_positions,species_at_sites,species"

NOTHING = {
    "lattice_vectors": None,
    "cartesian_site_positions": None,
    "species_at_sites": None,
    "species": None,
}


class Response:
    """A NOMAD answer with a status, a JSON body and headers."""

    def __init__(
        self,
        body: dict[str, Any] | None = None,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ):
        self._body = body or {}
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error", response=self)

    def json(self) -> dict[str, Any]:
        return self._body


class FakeNomad:
    """Stands in for the NOMAD API: keeps every request it gets, answers a
    search with one entry (of workflow `workflow_name`) and an `entries`
    request with `entry`. With `failure` set, every request gets that answer,
    or raises it."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.entry: dict[str, Any] = {}
        self.workflow_name: str | None = None
        self.failure: Response | Exception | None = None

    def post(self, url: str, json: dict[str, Any], **kwargs: Any) -> Response:
        self.requests.append((url, json))
        if isinstance(self.failure, Exception):
            raise self.failure
        if self.failure is not None:
            return self.failure
        if "entries" in json:
            return Response({"entries": {"entry-1": self.entry}})
        hit: dict[str, Any] = {"entry_id": "entry-1"}
        if self.workflow_name is not None:
            hit["results"] = {"method": {"workflow_name": self.workflow_name}}
        return Response(
            {"search": {"entry-1": hit, "m_response": {"pagination": {"total": 1}}}}
        )

    @property
    def archive_request(self) -> dict[str, Any]:
        """What was asked of the archive of the one entry."""
        (entries,) = [body["entries"] for _, body in self.requests if "entries" in body]
        return entries["entry-1"]["archive"]


@pytest.fixture
def nomad(monkeypatch: pytest.MonkeyPatch) -> FakeNomad:
    fake = FakeNomad()
    monkeypatch.setattr(
        requests.Session, "post", lambda self, url, **kwargs: fake.post(url, **kwargs)
    )
    return fake


@pytest.fixture
def client(nomad: FakeNomad) -> TestClient:
    gateway = OptimadeGateway(
        base_url="http://testserver",
        nomad_api_url="http://nomad.test/api/v1",
        nomad_api_token=None,
        index=IndexApp(
            provider=Provider(
                prefix="nomad",
                name="NOMAD",
                description="NOMAD test provider",
                homepage="https://nomad-lab.eu",
            ),
        ),
    )
    app = calculations.app.create_app(gateway)
    return TestClient(app, raise_server_exceptions=False)


def rows(matrix: list[list[float]]) -> list[Any]:
    """`matrix`, allowing only for floating-point rounding."""
    return [pytest.approx(row) for row in matrix]


def archive(systems: list[dict[str, Any] | None]) -> dict[str, Any]:
    return {"archive": {"run": [{"system": systems}]}}


def species(name: str, symbol: str) -> dict[str, Any]:
    return {"name": name, "chemical_symbols": [symbol], "concentration": [1.0]}


@pytest.mark.parametrize(
    "entry, attributes",
    [
        (
            # NOMAD keeps the place of the systems that were not asked for.
            archive(
                [
                    None,
                    {
                        "atoms": {
                            "lattice_vectors": [
                                [2e-10, 0, 0],
                                [0, 3e-10, 0],
                                [0, 0, 4e-10],
                            ],
                            "positions": [[0, 0, 0], [1e-10, 1.5e-10, 2e-10]],
                            "labels": ["Si", "Si"],
                            "periodic": [True, True, True],
                        }
                    },
                ]
            ),
            {
                "lattice_vectors": rows([[2.0, 0, 0], [0, 3.0, 0], [0, 0, 4.0]]),
                "cartesian_site_positions": rows([[0, 0, 0], [1.0, 1.5, 2.0]]),
                "species_at_sites": ["Si", "Si"],
                "species": [species("Si", "Si")],
            },
        ),
        (
            archive([{"atoms": {"labels": ["Fe1", "O", "Fe2", "O", "Q"]}}]),
            {
                "lattice_vectors": None,
                "cartesian_site_positions": None,
                "species_at_sites": ["Fe1", "O", "Fe2", "O", "Q"],
                "species": [
                    species("Fe1", "Fe"),
                    species("O", "O"),
                    species("Fe2", "Fe"),
                    species("Q", "X"),
                ],
            },
        ),
        (archive([{}]), NOTHING),
        (
            {"archive": {"m_errors": [{"error_type": "NOTFOUND", "message": "..."}]}},
            NOTHING,
        ),
        ({"m_errors": [{"error_type": "NOACCESS", "message": "..."}]}, NOTHING),
    ],
    ids=[
        "last-of-two-systems",
        "labels-only",
        "system-without-atoms",
        "no-systems",
        "entry-not-visible",
    ],
)
def test_structure_fields_are_served(client, nomad, entry, attributes):
    nomad.entry = entry

    response = client.get("/structures", params={"response_fields": FIELDS})

    assert response.status_code == 200, response.text
    assert response.json()["data"][0]["attributes"] == attributes


@pytest.mark.parametrize(
    "periodic, dimension_types",
    [([True, True, False], [1, 1, 0]), ([False, False, False], [0, 0, 0])],
    ids=["slab", "molecule"],
)
def test_dimension_types_follow_periodicity(client, nomad, periodic, dimension_types):
    nomad.entry = archive([{"atoms": {"periodic": periodic}}])

    response = client.get("/structures", params={"response_fields": "dimension_types"})

    assert response.json()["data"][0]["attributes"] == {
        "dimension_types": dimension_types
    }


@pytest.mark.parametrize(
    "workflow_name, system",
    [
        ("GeometryOptimization", "system[-1]"),
        ("MolecularDynamics", "system[0]"),
        ("molecular_dynamics", "system[0]"),
        ("SinglePoint", "system[-1]"),
        (None, "system[-1]"),
    ],
    ids=[
        "geometry-optimisation-last",
        "molecular-dynamics-first",
        "molecular-dynamics-old-name-first",
        "single-point-last",
        "no-workflow-last",
    ],
)
def test_served_system_depends_on_the_workflow(client, nomad, workflow_name, system):
    nomad.workflow_name = workflow_name

    response = client.get("/structures", params={"response_fields": FIELDS})

    assert response.status_code == 200, response.text
    assert {url for url, _ in nomad.requests} == {
        "http://nomad.test/api/v1/graph/query"
    }
    assert nomad.archive_request == {
        "run[0]": {
            system: {
                "atoms": {
                    "positions": "*",
                    "labels": "*",
                    "lattice_vectors": "*",
                    "periodic": "*",
                }
            }
        }
    }
    assert "results.method.workflow_name" not in response.text


def test_no_archive_fetch_without_archive_fields(client, nomad):
    client.get("/structures", params={"response_fields": "nelements"})

    assert not [body for _, body in nomad.requests if "entries" in body]


@pytest.mark.parametrize(
    "failure, status_code, retry_after",
    [
        (Response(status_code=429, headers={"Retry-After": "5"}), 429, "5"),
        (Response(status_code=429), 429, None),
        (Response(status_code=504), 504, None),
        (requests.ReadTimeout("read timed out"), 504, None),
        (requests.ConnectTimeout("connect timed out"), 504, None),
        (Response(status_code=500), 502, None),
        (Response(status_code=503), 502, None),
        (requests.ConnectionError("connection reset"), 502, None),
        (Response(status_code=422), 500, None),
    ],
    ids=[
        "rate-limited-with-retry-after",
        "rate-limited",
        "nomad-gateway-timeout",
        "read-timeout",
        "connect-timeout",
        "nomad-server-error",
        "nomad-unavailable",
        "connection-failure",
        "request-rejected-by-nomad",
    ],
)
def test_nomad_failures_are_translated(
    client, nomad, failure, status_code, retry_after
):
    nomad.failure = failure

    response = client.get("/structures")

    assert response.status_code == status_code
    assert response.headers.get("Retry-After") == retry_after
    assert response.json()["errors"][0]["status"] == str(status_code)


@pytest.mark.parametrize(
    "path, status_code",
    [
        ("/structures/entry-1?dimension_slices=dim_sites[0:1:1]", 501),
        ("/structures?dimension_slices=dim_sites[0:1:1]", 400),
    ],
    ids=["single-entry-not-implemented", "listing-not-a-parameter"],
)
def test_dimension_slices(client, nomad, path, status_code):
    assert client.get(path).status_code == status_code
