import asyncio
from pathlib import Path

import httpx
import pytest

import app.main
from libraryapi.pergamum import PergamumDownloader

FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeRequest:
    """Stands in for PergamumWebServiceRequest: returns a saved busca_marc reply."""

    def __init__(self, xml: str | None) -> None:
        self.xml = xml
        self.calls: list[int] = []

    async def busca_marc(self, cod_acervo: int) -> str | None:
        self.calls.append(cod_acervo)
        return self.xml


@pytest.fixture
def downloader(monkeypatch):
    """A fresh PergamumDownloader plugged into the app, with no network access.

    Use ``downloader.serve(url, xml)`` to choose what busca_marc returns for a URL.
    """
    instance = PergamumDownloader()

    def serve(url: str, xml: str | None) -> FakeRequest:
        fake = FakeRequest(xml)
        instance.base[url] = fake  # type: ignore[assignment]
        return fake

    instance.serve = serve  # type: ignore[attr-defined]
    monkeypatch.setattr(app.main, "pergamumDownloader", instance)
    return instance


@pytest.fixture
def api():
    """Call the app in-process: ``api("GET", "/path", headers=..., params=...)``."""

    def call(method: str, url: str, **kwargs) -> httpx.Response:
        async def run() -> httpx.Response:
            transport = httpx.ASGITransport(app=app.main.app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                return await client.request(method, url, **kwargs)

        return asyncio.run(run())

    return call
