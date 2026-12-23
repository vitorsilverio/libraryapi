"""PergamumWebServiceRequest talking SOAP through zeep and httpx, without network.

A real WSDL and a real busca_marc reply saved from UDESC are served by an
httpx.MockTransport, so updates to zeep, httpx or lxml are exercised end to end.
"""

import asyncio
import gzip

import httpx
import pytest

import libraryapi.pergamum as pergamum
from libraryapi.pergamum import PergamumWebServiceException
from libraryapi.pergamum import PergamumWebServiceRequest
from tests.conftest import read_fixture

SERVER = "https://pergamumweb.udesc.br/pergamum/web_service/servidor_ws.php"


class FakePergamum:
    """Answers like a Pergamum server; records every request it receives."""

    def __init__(self, wsdl_status=200, soap_reply=None):
        self.wsdl_status = wsdl_status
        self.soap_reply = soap_reply or read_fixture(
            "busca_marc_response_udesc_64967.xml"
        )
        self.gzip_soap = False
        self.invalid_replies = 0  # answer this many POSTs with a broken body
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "GET":
            return httpx.Response(
                self.wsdl_status, text=read_fixture("servidor_ws.wsdl")
            )
        headers = {"Content-Type": "text/xml"}
        body = self.soap_reply.encode("utf-8")
        if self.invalid_replies:
            self.invalid_replies -= 1
            # gzip bytes sent without Content-Encoding: not XML for zeep
            body = gzip.compress(body)
        elif self.gzip_soap and "gzip" in request.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body)
            headers["Content-Encoding"] = "gzip"
        return httpx.Response(200, content=body, headers=headers)


@pytest.fixture
def server(monkeypatch):
    fake = FakePergamum()
    transport = httpx.MockTransport(fake.handle)
    real_async_client = pergamum.AsyncClient
    real_transport = pergamum.AsyncTransport

    monkeypatch.setattr(
        pergamum,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=transport, **kwargs),
    )
    monkeypatch.setattr(
        pergamum,
        "AsyncTransport",
        lambda **kwargs: real_transport(
            wsdl_client=httpx.Client(transport=transport), **kwargs
        ),
    )
    return fake


def soap_posts(server: FakePergamum) -> list[httpx.Request]:
    return [r for r in server.requests if r.method == "POST"]


def test_busca_marc_returns_the_dados_marc_xml(server):
    xml = asyncio.run(PergamumWebServiceRequest(SERVER).busca_marc(64967))
    assert xml is not None
    assert "<Dados_marc>" in xml
    assert "Assim falou Zaratustra" in xml


def test_wsdl_is_requested_from_the_given_url(server):
    PergamumWebServiceRequest(SERVER)
    assert str(server.requests[0].url) == f"{SERVER}?wsdl"


def test_short_url_gets_the_web_service_path(server):
    PergamumWebServiceRequest("https://pergamumweb.udesc.br/pergamum")
    assert str(server.requests[0].url) == f"{SERVER}?wsdl"


def test_soap_call_goes_to_given_url_not_wsdl_address(server):
    # The WSDL advertises https://pergamumweb.udesc.br:6000/..., which is
    # firewalled on most Pergamum servers.
    assert ":6000/" in read_fixture("servidor_ws.wsdl")
    asyncio.run(PergamumWebServiceRequest(SERVER).busca_marc(64967))
    (post,) = soap_posts(server)
    assert str(post.url) == SERVER


def test_soap_request_carries_the_record_id(server):
    asyncio.run(PergamumWebServiceRequest(SERVER).busca_marc(64967))
    (post,) = soap_posts(server)
    body = post.content.decode()
    assert "busca_marc" in body
    assert ">64967</codigo_acervo_temp>" in body


def test_gzip_reply_is_decoded(server):
    server.gzip_soap = True
    xml = asyncio.run(PergamumWebServiceRequest(SERVER).busca_marc(64967))
    assert xml is not None and "<Dados_marc>" in xml


def test_reply_that_is_not_xml_is_retried_once_accepting_any_encoding(server):
    server.invalid_replies = 1
    xml = asyncio.run(PergamumWebServiceRequest(SERVER).busca_marc(64967))
    assert xml is not None and "<Dados_marc>" in xml
    encodings = [p.headers["Accept-Encoding"] for p in soap_posts(server)]
    assert len(encodings) == 2 and encodings[1] == "*"


def test_reply_that_is_never_xml_does_not_retry_forever(server):
    server.invalid_replies = 100
    assert asyncio.run(PergamumWebServiceRequest(SERVER).busca_marc(64967)) is None
    assert len(soap_posts(server)) == 2


def test_wsdl_http_error_becomes_pergamum_exception(server):
    server.wsdl_status = 404
    with pytest.raises(PergamumWebServiceException) as exc_info:
        PergamumWebServiceRequest(SERVER)
    assert "404" in exc_info.value.message


def test_unreachable_server_becomes_pergamum_exception(monkeypatch):
    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    transport = httpx.MockTransport(refuse)
    real_transport = pergamum.AsyncTransport
    monkeypatch.setattr(
        pergamum,
        "AsyncTransport",
        lambda **kwargs: real_transport(
            wsdl_client=httpx.Client(transport=transport), **kwargs
        ),
    )
    with pytest.raises(PergamumWebServiceException):
        PergamumWebServiceRequest(SERVER)


def test_soap_failure_returns_none(server):
    server.soap_reply = "<html>Internal error</html>"
    assert asyncio.run(PergamumWebServiceRequest(SERVER).busca_marc(64967)) is None
