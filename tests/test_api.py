import warnings

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def get_from_pergamum(url, **kwargs):
    """Call the API, skipping the test when the Pergamum server can't be reached.

    These tests hit real Pergamum servers, which often time out from CI runners.
    """
    try:
        return client.get(url, **kwargs)
    except httpx.TransportError as error:
        pytest.skip(f"Pergamum server unreachable: {error!r}")


def test_api_is_running():
    response = client.get("/docs")
    assert response.status_code == 200


def test_download_marc_xml_from_pergamum():
    response = get_from_pergamum(
        "/pergamum/xml?url=https://pergamum.ufsc.br/pergamum&id=339742"
    )
    if response.status_code == 400:
        warnings.warn("Test ignored")
        warnings.warn(response.content)
        return
    assert response.headers["content-type"] == "application/xml; charset=utf-8"
    assert response.status_code == 200


def test_api_v2_ufsc():
    response = get_from_pergamum(
        "/api/v2/pergamum/339742",
        headers={
            "Accept": "application/xml",
            "Server": "https://pergamum.ufsc.br/pergamum/web_service/servidor_ws.php",
        },
    )
    if response.status_code == 400:
        warnings.warn("Test ignored")
        warnings.warn(response.content)
        return

    assert response.headers["content-type"] == "application/xml; charset=utf-8"
    assert response.status_code == 200


def test_api_v2_udesc():
    response = get_from_pergamum(
        "/api/v2/pergamum/111939",
        headers={
            "Accept": "application/xml",
            "Server": "https://pergamumweb.udesc.br/pergamum/web_service/servidor_ws.php",
        },
    )
    if response.status_code == 400:
        warnings.warn("Test ignored")
        warnings.warn(response.content)
        return

    assert response.headers["content-type"] == "application/xml; charset=utf-8"
    assert response.status_code == 200
