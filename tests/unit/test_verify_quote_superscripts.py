"""A power of ten from the source XML to the answer of ``verify_quote``.

The check compared a quote with the published text, and that text said ``109``
for 10 to the 9: it confirmed the wrong number.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from lovspor.mcp import CorpusReader
from lovspor.rendering.markdown_renderer import render_markdown
from lovspor.storage.manifest import Manifest, ManifestRecord, write_manifest

_SLUG = "forskrift-om-grenser"
_SOURCE = """<!DOCTYPE html><html lang="nb"><body><main><section><h2>Kapittel 1</h2>
<article class="legalArticle"><h3 class="legalArticleHeader">
<span class="legalArticleValue">§ 4</span>. <span class="legalArticleTitle">Grenser</span></h3>
<article class="legalP">Aktivitet over 1 x 10<sup>9</sup> Bq, eller 2 x 10<sup>-7</sup> Bq per
500 m<sup>2</sup>, og 5 x 10<sup>n</sup> etter avtale.</article>
<article class="legalP">CO<sup>2</sup>-utslipp og &#916;<sup>9</sup>-THC over
3 x 10<sup>-6</sup>K<sup>-1</sup>, eller 4 x 10<sup>12</sup> Bq.</article>
<article class="legalP">Renten er 8 <sup>1</sup>/<sub>3</sub> prosent.</article>
<article class="legalP">Grensen er 20<sup>2</sup></article></article></section></main>
</body></html>"""


@pytest.fixture
def reader(tmp_path: Path) -> CorpusReader:
    path = f"forskrifter/{_SLUG}.md"
    record = ManifestRecord(
        doc_type="forskrift",
        xml_hash="a" * 64,
        markdown_path=path,
        source_dataset="gjeldende-sentrale-forskrifter",
        last_seen=datetime(2026, 12, 1, tzinfo=UTC),
        status="current",
        slug=_SLUG,
        title="Forskrift om grenser",
    )
    write_manifest(
        Manifest(generated_at=datetime.now(UTC), documents={"sf-1": record}),
        tmp_path / "manifest.json",
    )
    (tmp_path / "forskrifter").mkdir()
    body = render_markdown(_SOURCE.encode())
    (tmp_path / path).write_text(f"---\nid: sf-1\n---\n\n{body}", encoding="utf-8")
    return CorpusReader(tmp_path)


@pytest.mark.parametrize(
    "quote",
    [
        "Aktivitet over 1 x 10^9 Bq",
        "Aktivitet over 1 x 10\N{SUPERSCRIPT NINE} Bq",
        "Aktivitet over 1 x 10^{9} Bq",
        "2 x 10^-7 Bq",
        "2 x 10\N{SUPERSCRIPT MINUS}\N{SUPERSCRIPT SEVEN} Bq",
        "per 500 m2",
        "per 500 m\N{SUPERSCRIPT TWO}, og",
        "per 500 m^2, og",
        "5 x 10\N{SUPERSCRIPT LATIN SMALL LETTER N} etter avtale",
        # Plain letters with a raised figure read the same with and without the raise.
        "CO\N{SUPERSCRIPT TWO}-utslipp og",
        "CO^2-utslipp og",
        "CO2-utslipp og",
        "\N{GREEK CAPITAL LETTER DELTA}9-THC over",
        "\N{GREEK CAPITAL LETTER DELTA}\N{SUPERSCRIPT NINE}-THC over",
        # A quote may end at the exponent, whatever follows it in the text.
        "over 3 x 10^{-6}",
        "over 3 x 10\N{SUPERSCRIPT MINUS}\N{SUPERSCRIPT SIX}",
        "3 x 10^{-6}K^-1",
        "Renten er 8 1/3 prosent",
        "Renten er 8 \N{SUPERSCRIPT ONE}/3 prosent",
        "Renten er 8 \N{SUPERSCRIPT ONE}/\N{SUBSCRIPT THREE} prosent",
        "Grensen er 20",
    ],
)
def test_the_right_power_is_confirmed_in_every_notation(reader: CorpusReader, quote: str) -> None:
    assert reader.verify_quote(_SLUG, "4", quote)["verified"] is True


@pytest.mark.parametrize(
    "quote",
    [
        "Aktivitet over 1 x 109 Bq",
        "Aktivitet over 1 x 10^8 Bq",
        "Aktivitet over 1 x 10\N{SUPERSCRIPT EIGHT} Bq",
        "Aktivitet over 1 x 10 9 Bq",
        "2 x 10-7 Bq",
        "2 x 10^7 Bq",
        "per 500 m3",
        "5 x 10n etter avtale",
        "eller 4 x 10^1",
        "eller 4 x 10\N{SUPERSCRIPT ONE}",
        # The limit is 20, with a note 2.
        "Grensen er 202",
        "Grensen er 20^2",
        "Grensen er 20\N{SUPERSCRIPT TWO}",
    ],
)
def test_another_number_is_not_confirmed(reader: CorpusReader, quote: str) -> None:
    assert reader.verify_quote(_SLUG, "4", quote)["verified"] is False


def test_the_section_is_read_with_its_exponents(reader: CorpusReader) -> None:
    assert "1 x 10^9 Bq, eller 2 x 10^-7 Bq" in reader.get_section(_SLUG, "4")["body"]
