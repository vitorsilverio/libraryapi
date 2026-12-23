"""Checks against real Pergamum servers. Not run by default, nor in CI.

Run them by hand from time to time to see which servers still answer:

    poetry run pytest -m integration -v

Servers may block, time out or upgrade to a Pergamum version without the SOAP
web service at any moment, so a failure here means "check this server", not
necessarily a bug. The list below answered busca_marc in December 2026.
"""

import io

import pymarc
import pytest

import app.main
from libraryapi.pergamum import PergamumDownloader

pytestmark = [
    pytest.mark.integration,
    # Each test opens clients to a real server that the app never closes.
    pytest.mark.filterwarnings("ignore::ResourceWarning"),
    pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning"),
]

SERVERS = {
    # Estaduais
    "UDESC": ("https://pergamumweb.udesc.br/pergamum", 64967),
    "Unioeste": ("https://pergamum.unioeste.br/pergamum", 1000),
    "Unimontes": ("https://pergamum.unimontes.br/pergamum", 1000),
    # Federais
    "UFSC": ("https://pergamum.ufsc.br/pergamum", 1000),
    "UFV": ("https://pergamum.ufv.br/pergamum", 1000),
    "UFMS": ("https://pergamum.ufms.br/pergamum", 1000),
    "UFAL": ("https://pergamum.ufal.br/pergamum", 1000),
    "UFPel": ("https://pergamum.ufpel.edu.br/pergamum", 10000),
    "IFES": ("https://pergamum.ifes.edu.br/pergamum", 1000),
}
# Also serve the SOAP web service, but fail for reasons on their side:
# - UFES, UFC and UFVJM: incomplete TLS certificate chain.
# - UFPE: declares UTF-8 but sends Latin-1, so the reply is not valid XML.


@pytest.fixture(autouse=True)
def fresh_downloader(monkeypatch):
    monkeypatch.setattr(app.main, "pergamumDownloader", PergamumDownloader())


@pytest.mark.parametrize("name", SERVERS)
def test_server_returns_marcxml(api, name):
    url, record_id = SERVERS[name]
    response = api(
        "GET",
        f"/api/v2/pergamum/{record_id}",
        params={"url": f"{url}/web_service/servidor_ws.php"},
        headers={"Accept": "application/xml"},
    )
    assert response.status_code == 200, response.text
    (record,) = pymarc.parse_xml_to_array(io.BytesIO(response.content))
    assert record["001"].data == str(record_id)
    assert record.get_fields("245"), "record has no title"


@pytest.mark.parametrize("media_type", ["application/marc", "text/plain"])
def test_v1_routes_against_udesc(api, media_type):
    route = {"application/marc": "/pergamum/mrc", "text/plain": "/pergamum/mrk"}
    url, record_id = SERVERS["UDESC"]
    response = api("GET", route[media_type], params={"url": url, "id": record_id})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(media_type)
