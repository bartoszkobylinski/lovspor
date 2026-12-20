"""An Innst. L served by the forarbeider tools (#1373, D10 Innst. L C2, C4, C4a, C5).

Every file is the simple path's own bytes for Innst. 142 L (2024-2025) from the
served Storting XML (``forarbeider_mcp_fixtures.published_innst``); a refusal
case edits those bytes the way a hand-edited or drifted file would.
"""

from pathlib import Path
from typing import Any

import pytest

from lovspor.errors import ForarbeiderCorpusError
from lovspor.mcp_forarbeider import BASIS, ForarbeiderDataset, count_served
from lovspor.mcp_forarbeider_innst import OPENING, remark_snippet
from lovspor.status_labels import INNST_NOT_FOLLOWED, INNST_NOTICE, quoted
from tests.unit.forarbeider_mcp_fixtures import (
    FIRST,
    INNST_ID,
    publish,
    published,
    published_innst,
    write,
)

PAGE = (
    "https://www.stortinget.no/no/Saker-og-publikasjoner/Publikasjoner/Innstillinger"
    "/Stortinget/2024-2025/inns-202425-142l/"
)
INNST_KEYS = {
    "source_terms",
    "stortinget_page_url",
    "parliamentary_case",
    "committee",
    "proposals",
    "law_decisions",
    "adoption",
    "amended_acts",
}
REMARK = "Komiteens flertall, medlemmene fra Arbeiderpartiet"


def _dataset(tmp_path: Path, payload: bytes | None = None) -> ForarbeiderDataset:
    write(tmp_path, INNST_ID, published_innst() if payload is None else payload)
    return ForarbeiderDataset(tmp_path)


def _first_items(answer: dict[str, Any]) -> list[tuple[str, Any]]:
    return list(answer.items())[:2]


# --- C4: the notice in every answer ---------------------------------------------------


def test_a_row_opens_with_the_notice_then_the_label(tmp_path: Path) -> None:
    (row,) = _dataset(tmp_path).list_forarbeider()["documents"]
    assert _first_items(row) == [("status_notice", INNST_NOTICE), ("historical_label", None)]
    assert row["document_type"] == "innst-l"
    assert (row["session"], row["proposition_number"]) == ("2024-2025", 142)
    assert row["source_url"].startswith("https://data.stortinget.no/eksport/publikasjon?")


def test_a_search_hit_opens_with_the_notice(tmp_path: Path) -> None:
    (hit,) = _dataset(tmp_path).search_forarbeider("partnerdrap")["results"]
    assert _first_items(hit) == [("status_notice", INNST_NOTICE), ("historical_label", None)]


@pytest.mark.parametrize("part", [None, 1, 3])
def test_the_whole_document_and_each_part_carry_the_notice(
    tmp_path: Path, part: int | None
) -> None:
    served = _dataset(tmp_path).get_forarbeider(INNST_ID, part)
    assert served["status_notice"] == INNST_NOTICE
    assert list(served).index("status_notice") < list(served).index("body")
    assert served["body"].startswith(f"{quoted(INNST_NOTICE)}\n\n")
    assert served["body"].count(INNST_NOTICE) == 1


def test_a_part_of_a_recommendation_not_followed_opens_with_notice_and_label(
    tmp_path: Path,
) -> None:
    dataset = _dataset(tmp_path, published_innst(rejected=True))
    served = dataset.get_forarbeider(INNST_ID, 2)
    opening = f"{quoted(INNST_NOTICE)}\n\n{quoted(INNST_NOT_FOLLOWED)}\n\nSource: <https://"
    assert served["body"].startswith(opening)
    assert served["historical_label"] == INNST_NOT_FOLLOWED
    assert served["adoption"]["state"] == "ikke fulgt"
    (row,) = dataset.list_forarbeider()["documents"]
    assert _first_items(row) == [
        ("status_notice", INNST_NOTICE),
        ("historical_label", INNST_NOT_FOLLOWED),
    ]


def test_a_prop_answer_gains_no_innst_field(tmp_path: Path) -> None:
    publish(tmp_path)
    (row,) = ForarbeiderDataset(tmp_path).list_forarbeider()["documents"]
    assert "status_notice" not in row
    assert not INNST_KEYS & set(row)
    part = ForarbeiderDataset(tmp_path).get_forarbeider(FIRST, 2)
    assert part["body"].startswith("Source: <https://")


# --- C5 and C2: fields of their own, not labels ---------------------------------------


def test_adoption_source_terms_and_page_are_fields_of_their_own(tmp_path: Path) -> None:
    (row,) = _dataset(tmp_path).list_forarbeider()["documents"]
    adoption = row["adoption"]
    assert {key: adoption[key] for key in ("state", "vote_ids", "references")} == {
        "state": "vedtatt",
        "vote_ids": [24171],
        "references": ["vedtak-202425-034"],
    }
    digests = {source["sha256"] for source in row["link_sources"]}
    assert adoption["votes"] and all(vote["source"] in digests for vote in adoption["votes"])
    assert row["source_terms"]["attribution"] == "Kilde: Stortinget"
    assert "NLOD" in row["source_terms"]["terms"]
    assert row["stortinget_page_url"] == PAGE
    assert (row["parliamentary_case"], row["committee"]) == (100890, "justiskomiteen")
    assert row["law_decisions"][0]["export_id"] == "vedtak-202425-034"
    assert row["amended_acts"] == ["LOV-1981-05-22-25", "LOV-2006-05-19-16"]
    assert set(row["labels"]) == {"attachments", "completeness"}


def test_innst_fields_are_consistent_across_all_answer_types(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path)
    (row,) = dataset.list_forarbeider()["documents"]
    (hit,) = dataset.search_forarbeider("partnerdrap")["results"]
    whole = dataset.get_forarbeider(INNST_ID)
    part = dataset.get_forarbeider(INNST_ID, 1)

    for answer in (hit, whole, part):
        assert {key: answer[key] for key in INNST_KEYS} == {key: row[key] for key in INNST_KEYS}
        assert not INNST_KEYS & set(answer["labels"])


def test_the_basis_stays_section_14_and_nlod_only_names_the_source_terms(tmp_path: Path) -> None:
    served = _dataset(tmp_path).get_forarbeider(INNST_ID)
    assert served["basis"] == BASIS == served["front_matter"]["basis"]
    assert served["front_matter"]["source_license"] is None
    holding = [key for key, value in served.items() if "NLOD" in str(value)]
    assert sorted(holding) == ["front_matter", "source_terms"]


# --- refusals: unreadable with the reason, never the other documents ------------------


def _refused(tmp_path: Path, payload: bytes, reason: str) -> None:
    dataset = _dataset(tmp_path, payload)
    publish(tmp_path)
    listing = dataset.list_forarbeider()
    assert [row["document_id"] for row in listing["documents"]] == [FIRST]
    assert reason in listing["unreadable"][0]["reason"]
    assert dataset.search_forarbeider("partnerdrap")["results"] == []
    with pytest.raises(ForarbeiderCorpusError, match=reason):
        dataset.get_forarbeider(INNST_ID)


def test_an_innst_without_its_notice_is_never_served(tmp_path: Path) -> None:
    payload = published_innst().replace(f"{quoted(INNST_NOTICE)}\n\n".encode(), b"", 1)
    _refused(tmp_path, payload, "without the Innst. L notice")


def test_a_notice_only_inside_a_part_does_not_count(tmp_path: Path) -> None:
    payload = published_innst().decode().replace(f"{quoted(INNST_NOTICE)}\n\n", "", 1)
    payload = payload.replace("## Sammendrag", quoted(INNST_NOTICE), 1)
    _refused(tmp_path, payload.encode(), "without the Innst. L notice")


def test_not_followed_without_its_label_is_never_served(tmp_path: Path) -> None:
    payload = published_innst(rejected=True)
    label = f"{quoted(INNST_NOT_FOLLOWED)}\n\n".encode()
    assert label in payload
    _refused(tmp_path, payload.replace(label, b"", 1), "adoption 'ikke fulgt'")


def test_the_label_on_an_adopted_innst_is_never_served(tmp_path: Path) -> None:
    notice = f"{quoted(INNST_NOTICE)}\n\n"
    payload = (
        published_innst().decode().replace(notice, f"{notice}{quoted(INNST_NOT_FOLLOWED)}\n\n", 1)
    )
    _refused(tmp_path, payload.encode(), "adoption 'vedtatt'")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('adoption: {"state": "vedtatt"', 'adoption: {"state": "adopted"'),
        ("adoption: ", "outcome: "),
        ("source_terms: ", "terms: "),
    ],
)
def test_unreadable_innst_fields_are_never_served(tmp_path: Path, before: str, after: str) -> None:
    payload = published_innst().decode()
    assert before in payload
    _refused(tmp_path, payload.replace(before, after, 1).encode(), "no servable innst-l fields")


def test_the_innst_label_on_a_prop_is_never_served(tmp_path: Path) -> None:
    payload = published(document_id=FIRST).decode()
    payload = payload.replace("\n# ", f"\n{quoted(INNST_NOT_FOLLOWED)}\n\n# ", 1)
    write(tmp_path, FIRST, payload.encode())
    listing = ForarbeiderDataset(tmp_path).list_forarbeider()
    assert listing["documents"] == []
    assert "on a prop-l" in listing["unreadable"][0]["reason"]


# --- C4a: a snippet keeps the remark's speaker words ----------------------------------


def test_a_snippet_inside_a_remark_starts_at_its_speaker_words(tmp_path: Path) -> None:
    (hit,) = _dataset(tmp_path).search_forarbeider("innvendingen om at")["results"]
    assert hit["snippet"].startswith(f"{REMARK}, Fremskrittspartiet")
    assert "innvendingen om at" in hit["snippet"]


def test_a_match_far_into_a_remark_keeps_the_opening_before_an_ellipsis(tmp_path: Path) -> None:
    payload = published_innst().decode()
    anchor = "Flertallet merker seg særlig"
    assert payload.count(anchor) == 1
    far = anchor + " fyll" * 200 + " langt ute i merknaden"
    dataset = _dataset(tmp_path, payload.replace(anchor, far).encode())
    (hit,) = dataset.search_forarbeider("langt ute i merknaden")["results"]
    opening, _, window = hit["snippet"].partition(" … ")
    assert opening.startswith(REMARK)
    assert len(opening) <= OPENING
    assert "langt ute i merknaden" in window


def test_a_prop_snippet_keeps_its_plain_window(tmp_path: Path) -> None:
    publish(tmp_path)
    (hit,) = ForarbeiderDataset(tmp_path).search_forarbeider("kapittel 2")["results"]
    assert " … " not in hit["snippet"]


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (0, 3, "a" * 3),
        (OPENING, OPENING + 3, "a" * OPENING + "xyz"),
        (OPENING + 1, OPENING + 3, f"{'a' * OPENING} … yz"),
    ],
)
def test_the_snippet_rule(start: int, end: int, expected: str) -> None:
    """Within the opening the window reaches back to the paragraph's start; past it, the
    opening as published, then the window."""
    line = "a" * OPENING + "xyz" + "w" * 10
    assert remark_snippet(line, start, end) == expected


# --- counted like any served document -------------------------------------------------


def test_coverage_counts_the_innst_under_its_type() -> None:
    files = [(f"{INNST_ID}.md", published_innst()), (f"{FIRST}.md", published(document_id=FIRST))]
    count = count_served(files)
    assert (count.served, count.unreadable) == (2, 0)
    assert count.by_document_type["innst-l"] == count.by_document_type["prop-l"] == 1
