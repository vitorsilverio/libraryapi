import re
from xml.parsers.expat import ExpatError

import httpx
import xmltodict  # type: ignore
from httpx import AsyncClient
from pydantic import BaseModel
from pydantic import ValidationError
from pymarc import Field  # type: ignore
from pymarc import Record
from pymarc import Subfield
from zeep import AsyncClient as ZeepAsyncClient
from zeep.exceptions import TransportError
from zeep.exceptions import XMLSyntaxError
from zeep.proxy import AsyncServiceProxy
from zeep.transports import AsyncTransport

# Seconds to wait for the WSDL download (zeep's default is 300).
WSDL_TIMEOUT = 30


class PergamumWebServiceException(Exception):
    """Represents an exception object in the Pergamum Web Service"""

    def __init__(self, message: str) -> None:
        self.message = message


class DadosMarc(BaseModel):
    """Represents a Dados_marc object received from Pergamum Web Service"""

    paragrafo: list[str]
    indicador: list[str | None]
    descricao: list[str | None]


class PergamumWebServiceRequest:
    """Represents a connection that make requests to Pergamum Web Service"""

    def __init__(self, base_url: str) -> None:
        # zeep's AsyncTransport replaces this client's headers, so httpx's
        # default Accept-Encoding (gzip, deflate) is what gets sent.
        self.httpx_client = AsyncClient(follow_redirects=True)
        try:
            # Keep this for backward compatibility
            if "/web_service/servidor_ws.php" not in base_url:
                base_url = f"{base_url}/web_service/servidor_ws.php"
            self.client = ZeepAsyncClient(
                f"{base_url}?wsdl",
                transport=AsyncTransport(
                    client=self.httpx_client, timeout=WSDL_TIMEOUT
                ),
            )
        except TransportError as exc:
            raise PergamumWebServiceException(
                message=f"{base_url}?wsdl returned {exc.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            raise PergamumWebServiceException(
                message=f"Could not reach {base_url}?wsdl"
            ) from exc
        except FileNotFoundError as exc:
            raise PergamumWebServiceException(message="Server not found") from exc
        except XMLSyntaxError as exc:
            raise PergamumWebServiceException(
                "Invalid response from Pergamum WebService."
            ) from exc
        # Pergamum WSDLs often advertise the SOAP endpoint on a port that is
        # firewalled (usually :6000), so always call the URL we were given.
        self.service = AsyncServiceProxy(
            self.client, self.client.service._binding, address=base_url
        )

    async def busca_marc(self, cod_acervo: int) -> str | None:
        """Returns the xml response from the "busca_marc" operation"""
        try:
            with self.client.settings(force_https=False):
                return await self.service.busca_marc(codigo_acervo_temp=cod_acervo)

        except TransportError as e:
            # Some Pergamum servers send a body that does not parse as XML
            # for the negotiated encoding: retry once accepting any encoding.
            if (
                "Server returned response (200) with invalid XML:" in str(e)
                and self.httpx_client.headers.get("Accept-Encoding") != "*"
            ):
                self.httpx_client.headers.update({"Accept-Encoding": "*"})
                return await self.busca_marc(cod_acervo)
            return None

        except Exception:
            return None


class Conversor:
    """Transform the data retrieved by the Pergamum Web Service "busca_marc"
    request to Pymarc Fields and Records"""

    @staticmethod
    def parse_indicators(indicador: str | None) -> list[str]:
        """Return the two MARC indicators, blanks as " "."""
        # Pergamum WS writes indicators as f"{ind1}  {ind2} ", a blank
        # indicator being an empty string:
        # - '0  4 ' -> ["0", "4"]
        # - '  0 '  -> [" ", "0"]
        # - '1   '  -> ["1", " "]
        # - '   '   -> [" ", " "]
        # Repeated fields (split at "<br>") may carry an extra trailing space.
        indicators = [" ", " "]
        if not indicador:
            return indicators
        if "  " in indicador:
            first, second = indicador.split("  ", 1)
            indicators[0] = first.strip()[:1] or " "
            indicators[1] = second.strip()[:1] or " "
            return indicators
        # Older servers: 'X X' or 'X X '
        indicador = indicador.rstrip()
        if len(indicador) >= 3:
            indicators[0] = indicador[-3]
            indicators[1] = indicador[-1]
        elif indicador:
            indicators[0] = indicador[0]
        return indicators

    @staticmethod
    def build_field(paragrafo, indicador, descricao) -> Field:
        """Return Pymarc Field objects in order to build a Pymarc Record"""
        indicators = Conversor.parse_indicators(indicador)

        field = Field(tag=paragrafo.strip(), indicators=indicators)

        if descricao and ("$" in descricao):  # contains subfields
            # Subfields handling:
            # Split the contents at "$", ignoring the first one to avoid the
            # creation of an empty segment. Split them again getting the first
            # position as the subfield code and the rest as the value.
            subfields = [
                Subfield(code=subfield[0], value=subfield[2:].strip())
                for subfield in descricao[1:].split("$")
            ]
            field.subfields = subfields

        if int(paragrafo) < 10:  # Only control fields has "data" param
            field.data = descricao.replace("#", " ").strip()

        return field

    @staticmethod
    def convert_dados_marc_to_record(dados_marc: DadosMarc, id: int) -> Record:
        """Receive DadosMarc objects and build a Pymarc Record"""
        record = Record(leader=f"{' ' * 5}nam a22{' ' * 6}a 4500")

        for paragrafo, indicador, descricao in zip(
            dados_marc.paragrafo, dados_marc.indicador, dados_marc.descricao
        ):
            if not descricao:
                descricao = ""
            if indicador and "<br>" in indicador:
                for indicador, descricao in zip(
                    indicador.split("<br> "), descricao.split(" <br>")
                ):
                    record.add_field(
                        Conversor.build_field(paragrafo, indicador, descricao)
                    )
            elif descricao and "<br>" in descricao:
                for descricao in descricao.split("<br>"):
                    record.add_field(
                        Conversor.build_field(paragrafo, indicador, descricao)
                    )
            else:
                record.add_field(Conversor.build_field(paragrafo, indicador, descricao))

        # Ensure 001 control field has the correct control number

        for field_001 in record.get_fields("001"):
            record.remove_field(field_001)

        new_001_field = Field(tag="001", data=str(id))
        record.add_ordered_field(new_001_field)

        return record


class PergamumDownloader:
    """Handle the connection to the Pergamum Web Service and transform the
    retrieved data to several representations"""

    def __init__(self) -> None:
        self.base: dict[str, PergamumWebServiceRequest] = {}

    def _add_base(self, url: str) -> None:
        if url not in self.base:
            self.base[url] = PergamumWebServiceRequest(url)

    async def build_record(self, url: str, id: int) -> Record:
        """Build a Record object from the xml response, validated from
        the DadosMarc model"""
        self._add_base(url)
        xml_response = await self.base[url].busca_marc(id)
        if not xml_response:
            raise PergamumWebServiceException(
                "Failed to retrieve record from `busca_marc` service."
            )
        xml_response = re.sub(r"<br\s?/?>", "", xml_response)
        xml_response = re.sub(r"&", "&amp;", xml_response)
        xml_response = re.sub(r"&amp;lt;br&amp;gt;", "&lt;br&gt;", xml_response)
        try:
            parsed = xmltodict.parse(xml_response, strip_whitespace=False)
            dados = parsed["Dados_marc"] or {}
            if "Erro" in dados:
                # e.g. "Acervo não cadastrado ou sem título, verifique o cadastro !"
                raise PergamumWebServiceException(str(dados["Erro"]).strip())
            dados_marc = DadosMarc(**dados)
        except (ValidationError, ExpatError, KeyError, TypeError) as exc:
            raise PergamumWebServiceException(
                "Did not received a valid record. Make sure the id is valid"
            ) from exc
        return Conversor.convert_dados_marc_to_record(dados_marc, id)
