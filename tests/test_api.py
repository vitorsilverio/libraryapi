"""HTTP API: routes, media types and error responses, with no network access."""

import io
import json

import pymarc
import pytest

import libraryapi.pergamum as pergamum
from libraryapi.pergamum import PergamumWebServiceException
from tests.conftest import read_fixture

SERVER = "https://pergamumweb.udesc.br/pergamum/web_service/servidor_ws.php"
SHORT_SERVER = "https://pergamumweb.udesc.br/pergamum"


@pytest.fixture
def udesc(downloader):
    """busca_marc answers record 64967 for both URL styles."""
    xml = read_fixture("udesc_64967.xml")
    downloader.serve(SERVER, xml)
    return downloader.serve(SHORT_SERVER, xml)


def test_docs_are_served(api):
    assert api("GET", "/docs").status_code == 200
    assert api("GET", "/openapi.json").json()["paths"].keys() >= {
        "/api/v2/pergamum/{id}",
        "/pergamum/mrc",
        "/pergamum/xml",
        "/pergamum/mrk",
    }


# --- API v2 ---------------------------------------------------------------


def v2(api, accept=None, *, via="headers", id=64967):
    if via == "headers":
        headers = {"Server": SERVER}
        if accept:
            headers["Accept"] = accept
        return api("GET", f"/api/v2/pergamum/{id}", headers=headers)
    params = {"url": SERVER}
    if accept:
        params["media_type"] = accept
    return api("GET", f"/api/v2/pergamum/{id}", params=params)


@pytest.mark.parametrize("via", ["headers", "query"])
def test_v2_marcxml(api, udesc, via):
    response = v2(api, "application/xml", via=via)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/xml; charset=utf-8"
    assert response.content.startswith(b"<?xml version='1.0' encoding='utf-8'?>")
    (record,) = pymarc.parse_xml_to_array(io.BytesIO(response.content))
    assert record["001"].data == "64967"
    assert record["245"]["a"] == "Assim falou Zaratustra :"


@pytest.mark.parametrize("via", ["headers", "query"])
def test_v2_iso2709(api, udesc, via):
    response = v2(api, "application/marc", via=via)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/marc"
    assert response.headers["content-disposition"] == "attachment; filename=64967.mrc"
    (record,) = list(pymarc.MARCReader(response.content, to_unicode=True))
    assert record["100"]["a"] == "Nietzsche, Friedrich Wilhelm,"


@pytest.mark.parametrize("via", ["headers", "query"])
def test_v2_mnemonic(api, udesc, via):
    response = v2(api, "text/plain", via=via)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.headers["content-disposition"] == "attachment; filename=64967.mrk"
    lines = response.text.splitlines()
    assert lines[1] == "=001  64967"
    assert "=650  04$aFilosofia alemã" in lines


@pytest.mark.parametrize("accept", [None, "application/json", "*/*", "text/html"])
def test_v2_json_is_the_default(api, udesc, accept):
    response = v2(api, accept)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json; charset=utf-8"
    data = response.json()
    assert data["fields"][0] == {"001": "64967"}
    (record,) = list(pymarc.JSONReader(json.dumps(data)))
    assert record["260"]["b"] == "Civilização Brasileira,"


def test_query_params_win_over_headers(api, downloader):
    downloader.serve("https://other.example/ws", read_fixture("udesc_64967.xml"))
    response = api(
        "GET",
        "/api/v2/pergamum/64967",
        params={"url": "https://other.example/ws", "media_type": "text/plain"},
        headers={"Server": SERVER, "Accept": "application/xml"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; charset=utf-8"


def test_record_id_is_passed_to_busca_marc(api, downloader):
    fake = downloader.serve(SERVER, read_fixture("udesc_64967.xml"))
    v2(api, id=123)
    assert fake.calls == [123]


def test_v2_without_server(api, downloader):
    response = api("GET", "/api/v2/pergamum/64967")
    assert response.status_code == 400
    assert "Neither the server Header nor the URL query param" in response.text


def test_v2_id_must_be_an_integer(api, downloader):
    response = api("GET", "/api/v2/pergamum/abc", headers={"Server": SERVER})
    assert response.status_code == 422


# --- Errors from Pergamum ---------------------------------------------------


def assert_bad_request(response, message):
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == 400
    assert body["error"] == "BAD REQUEST"
    assert message in body["message"]


def test_record_not_found(api, downloader):
    downloader.serve(SERVER, read_fixture("erro_acervo_nao_cadastrado.xml"))
    assert_bad_request(v2(api), "cadastrado")


def test_busca_marc_failure(api, downloader):
    downloader.serve(SERVER, None)
    assert_bad_request(v2(api), "Failed to retrieve record")


def test_unexpected_reply(api, downloader):
    downloader.serve(SERVER, "<Dados_marc><paragrafo>245</paragrafo></Dados_marc>")
    assert_bad_request(v2(api), "Did not received a valid record")


def test_wsdl_failure(api, downloader, monkeypatch):
    def unreachable(url):
        raise PergamumWebServiceException(f"Could not reach {url}?wsdl")

    monkeypatch.setattr(pergamum, "PergamumWebServiceRequest", unreachable)
    assert_bad_request(v2(api), "Could not reach")


# --- API v1 (deprecated) -----------------------------------------------------


@pytest.mark.parametrize(
    ("route", "content_type"),
    [
        ("/pergamum/mrc", "application/marc"),
        ("/pergamum/xml", "application/xml; charset=utf-8"),
        ("/pergamum/mrk", "text/plain; charset=utf-8"),
    ],
)
def test_v1_routes(api, udesc, route, content_type):
    response = api("GET", route, params={"url": SHORT_SERVER, "id": 64967})
    assert response.status_code == 200
    assert response.headers["content-type"] == content_type
    assert udesc.calls == [64967]


@pytest.mark.parametrize("params", [{"url": SHORT_SERVER}, {"id": 64967}])
def test_v1_requires_url_and_id(api, downloader, params):
    assert api("GET", "/pergamum/xml", params=params).status_code == 422
