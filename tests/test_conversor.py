"""Conversion of busca_marc replies into pymarc records.

The fixtures are real replies saved from Pergamum servers (see tests/fixtures).
The expected .mrk files were checked by hand; if a dependency update changes
the output, these tests show exactly which field changed.
"""

import asyncio
import io
import json

import pymarc
import pytest

from libraryapi.pergamum import Conversor
from libraryapi.pergamum import DadosMarc
from libraryapi.pergamum import PergamumDownloader
from libraryapi.pergamum import PergamumWebServiceException
from tests.conftest import FakeRequest
from tests.conftest import read_fixture

RECORDS = ["udesc_64967", "udesc_1000", "udesc_10000", "ufsc_30000", "unioeste_1000"]


def fields(record: pymarc.Record) -> list[str]:
    # The leader is left out: as_marc() fills in the record length.
    return [str(field) for field in record.fields]


def build(xml: str, id: int = 42) -> pymarc.Record:
    downloader = PergamumDownloader()
    downloader.base["server"] = FakeRequest(xml)  # type: ignore[assignment]
    return asyncio.run(downloader.build_record("server", id))


@pytest.mark.parametrize(
    ("indicador", "expected"),
    [
        ("0  4 ", ["0", "4"]),
        ("1  0 ", ["1", "0"]),
        ("  0 ", [" ", "0"]),
        ("1   ", ["1", " "]),
        ("1  ", ["1", " "]),
        ("   ", [" ", " "]),
        ("0  4  ", ["0", "4"]),  # first part of a field repeated with <br>
        (" 0  4 ", ["0", "4"]),  # following parts keep a leading space
        ("0    ", ["0", " "]),
        ("", [" ", " "]),
        (None, [" ", " "]),
        # Older servers
        ("1 0", ["1", "0"]),
        ("1 0 ", ["1", "0"]),
    ],
)
def test_parse_indicators(indicador, expected):
    assert Conversor.parse_indicators(indicador) == expected


def test_build_field_with_subfields():
    field = Conversor.build_field(
        "245", "1  0 ", "$a Título :  $b subtítulo /  $c Autor."
    )
    assert field.tag == "245"
    assert list(field.indicators) == ["1", "0"]
    assert field.get_subfields("a") == ["Título :"]
    assert field.get_subfields("b") == ["subtítulo /"]
    assert field.get_subfields("c") == ["Autor."]


def test_build_control_field_replaces_hash_with_space():
    field = Conversor.build_field("008", "   ", "060307s2005####rjb ")
    assert field.is_control_field()
    assert field.data == "060307s2005    rjb"


def test_record_001_is_the_requested_id():
    record = Conversor.convert_dados_marc_to_record(
        DadosMarc(
            paragrafo=["001", "245"],
            indicador=["   ", "1  0 "],
            descricao=["UD000148481", "$a Título"],
        ),
        id=64967,
    )
    assert [f.data for f in record.get_fields("001")] == ["64967"]
    assert record.fields[0].tag == "001"


def test_missing_descricao_does_not_fail():
    record = Conversor.convert_dados_marc_to_record(
        DadosMarc(
            paragrafo=["245", "500"],
            indicador=["1  0 ", None],
            descricao=["$a Título", None],
        ),
        id=1,
    )
    assert record.get_fields("500")


@pytest.mark.parametrize("name", RECORDS)
def test_record_matches_expected_mrk(name):
    record = build(read_fixture(f"{name}.xml"))
    assert str(record) + "\n" == read_fixture(f"{name}.mrk")


def test_repeated_fields_separated_by_br():
    # 650 comes as one paragrafo with "<br>" in both indicador and descricao,
    # 020 has "<br>" only in descricao.
    record = build(read_fixture("udesc_10000.xml"))
    subjects = record.get_fields("650")
    assert [f.get_subfields("a")[0] for f in subjects] == [
        "Vanguarda (Estética)",
        "Pós-modernismo",
        "Modernismo (Arte)",
    ]
    assert all(list(f.indicators) == ["0", "4"] for f in subjects)
    assert [f.get_subfields("a")[0] for f in record.get_fields("020")] == [
        "8521302525",
        "(Broch.)",
    ]


@pytest.mark.parametrize("name", RECORDS)
def test_record_round_trips_through_every_format(name):
    record = build(read_fixture(f"{name}.xml"))

    # ISO 2709
    (from_marc,) = list(
        pymarc.MARCReader(io.BytesIO(record.as_marc()), to_unicode=True)
    )
    assert fields(from_marc) == fields(record)

    # MARCXML
    xml = pymarc.record_to_xml(record, namespace=True)
    (from_xml,) = pymarc.parse_xml_to_array(io.BytesIO(xml))
    assert fields(from_xml) == fields(record)

    # MARC-in-JSON
    (from_json,) = list(pymarc.JSONReader(record.as_json()))
    assert fields(from_json) == fields(record)
    assert json.loads(record.as_json())["fields"][0] == {"001": "42"}


def test_erro_reply_becomes_exception_with_pergamum_message():
    with pytest.raises(PergamumWebServiceException) as exc_info:
        build(read_fixture("erro_acervo_nao_cadastrado.xml"))
    assert "cadastrado" in exc_info.value.message


@pytest.mark.parametrize(
    "xml",
    [
        None,
        "",
        "<html>Service unavailable</html>",
        "not xml at all <",
        '<?xml version="1.0"?><Dados_marc></Dados_marc>',
        '<?xml version="1.0"?><Dados_marc><paragrafo>001</paragrafo></Dados_marc>',
    ],
)
def test_invalid_reply_becomes_exception(xml):
    with pytest.raises(PergamumWebServiceException):
        build(xml)
