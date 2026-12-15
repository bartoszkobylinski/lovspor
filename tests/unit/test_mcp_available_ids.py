"""The recovery list a failed section lookup returns, on long acts.

A short act's message names every ``§`` id. A long one (folketrygdloven has
hundreds) names the requested chapter's ids and the total, and points at
``list_sections`` for the rest: the full inventory cost thousands of tokens
per rejected citation and buried the few ids the caller could have meant.
"""

from pathlib import Path

import pytest

from lovspor.errors import CorpusNotFoundError
from lovspor.mcp import CorpusReader
from tests.unit.test_mcp import _record, _seed_corpus

_CHAPTERS = 12
_PER_CHAPTER = 8


def _long_body(*, blocks: bool = False) -> str:
    lines: list[str] = []
    for chapter in range(1, _CHAPTERS + 1):
        lines.append(f"## Kapittel {chapter}. Kapittel")
        for section in range(1, _PER_CHAPTER + 1):
            lines.append(f"### § {chapter}-{section}. Paragraf")
            lines.append(f"Tekst {chapter}-{section}.")
    lines.append("### § 3-2a. Innskutt")
    lines.append("Tekst.")
    if blocks:
        lines.append("### Vedlegg 1. Skjema")
        lines.append("Skjema.")
    return "\n".join(lines) + "\n"


def _reader(tmp_path: Path, body: str) -> CorpusReader:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="langloven", title="Langloven")},
        body_for={"langloven": body},
    )
    return CorpusReader(tmp_path)


def _missing_message(reader: CorpusReader, section_id: str) -> str:
    with pytest.raises(CorpusNotFoundError) as exc_info:
        reader.get_section("langloven", section_id)
    return str(exc_info.value)


def test_long_act_lists_only_the_requested_chapter(tmp_path: Path) -> None:
    msg = _missing_message(_reader(tmp_path, _long_body()), "3-99")
    chapter = ", ".join(f"§ 3-{n}" for n in range(1, _PER_CHAPTER + 1))
    total = _CHAPTERS * _PER_CHAPTER + 1
    assert msg == (
        "section '3-99' not found in 'langloven'; "
        f"available: in chapter 3: {chapter}, § 3-2a; "
        f"{total} § in total — call list_sections for the full list"
    )


def test_long_act_message_is_short(tmp_path: Path) -> None:
    msg = _missing_message(_reader(tmp_path, _long_body()), "3-99")
    assert "§ 11-1" not in msg
    assert len(msg) < 300


def test_long_act_unknown_chapter_names_the_chapters(tmp_path: Path) -> None:
    msg = _missing_message(_reader(tmp_path, _long_body()), "40-1")
    chapters = ", ".join(str(n) for n in range(1, _CHAPTERS + 1))
    assert msg.endswith(
        f"available: no § in chapter 40; chapters: {chapters}; "
        f"{_CHAPTERS * _PER_CHAPTER + 1} § in total — call list_sections for the full list"
    )


def test_long_act_unchaptered_request_names_the_chapters(tmp_path: Path) -> None:
    msg = _missing_message(_reader(tmp_path, _long_body()), "7")
    assert "available: chapters: 1, 2, 3," in msg
    assert "call list_sections for the full list" in msg


def test_long_act_still_counts_content_blocks(tmp_path: Path) -> None:
    msg = _missing_message(_reader(tmp_path, _long_body(blocks=True)), "3-99")
    assert msg.endswith(
        "call list_sections for the full list; "
        "1 non-§ content block(s) — call list_sections to see them"
    )


def test_validate_citation_reason_is_shortened_too(tmp_path: Path) -> None:
    result = _reader(tmp_path, _long_body()).validate_citation("§ 3-99 langloven")
    assert result["valid"] is False
    assert "in chapter 3: § 3-1," in result["reason"]
    assert "§ 12-1" not in result["reason"]


def test_short_act_keeps_the_full_list(tmp_path: Path) -> None:
    body = "### § 1-1. A\nx\n### § 2-1. B\ny\n"
    msg = _missing_message(_reader(tmp_path, body), "3-1")
    assert msg == "section '3-1' not found in 'langloven'; available: § 1-1, § 2-1"


def test_long_flat_act_gives_the_total_only(tmp_path: Path) -> None:
    body = "".join(f"### § {n}. P\nx\n" for n in range(1, 71))
    msg = _missing_message(_reader(tmp_path, body), "99")
    assert msg == (
        "section '99' not found in 'langloven'; "
        "available: 70 § in total — call list_sections for the full list"
    )


@pytest.mark.parametrize("count", [60, 61])
def test_inventory_cutoff_counts_sections_not_blocks(tmp_path: Path, count: int) -> None:
    body = "".join(f"### § 1-{n}. P\nx\n" for n in range(1, count + 1))
    body += "### Vedlegg 1. Skjema\nSkjema.\n"
    msg = _missing_message(_reader(tmp_path, body), "2-1")
    suffix = "1 non-§ content block(s) — call list_sections to see them"
    if count == 60:
        inventory = ", ".join(f"§ 1-{n}" for n in range(1, 61))
    else:
        inventory = (
            "no § in chapter 2; chapters: 1; 61 § in total — call list_sections for the full list"
        )
    assert msg == f"section '2-1' not found in 'langloven'; available: {inventory}; {suffix}"


def test_validate_citation_reason_matches_lookup_error(tmp_path: Path) -> None:
    reader = _reader(tmp_path, _long_body(blocks=True))
    expected = _missing_message(reader, "3-99")
    result = reader.validate_citation("§ 3-99 langloven")
    assert result["valid"] is False
    assert result["reason"] == expected
