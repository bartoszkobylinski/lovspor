"""What the start of an act is about, and what an answer must not let it pass for.

Five questions lie close together, and one answer can hold several of them: whether the act
as a whole has started, whether one provision has, whether the provision is in the corpus,
whether the citation is right, and whether the act applies to a case. The status of an act
answers the first one alone. These tests hold the others apart from it, through the built
server and over acts that are invented.
"""

import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lovspor import mcp, mcp_local
from lovspor.act_commencement import evaluate_act_commencement, with_commencement_notice
from lovspor.mcp import build_server
from tests.unit.commencement_support import ABOUT, tell
from tests.unit.local_dataset_fixtures import build_central, wire
from tests.unit.test_mcp import _FakeEmbedder, _record, _seed_corpus, _write_embedding_file
from tests.unit.test_mcp_act_commencement import _answer, _commit, _init_repository
from tests.unit.test_mcp_existing_calls import EXISTING_CALLS

NEW_YEARS_EVE = date(2026, 12, 31)
STARTED, WAITING = "ordensloven", "proveloven"
WORDS = {STARTED: "2006-01-01", WAITING: "Kongen bestemmer", "proveforskriften": "2027-01-01"}
WHOLE = "act_as_a_whole"
DOCUMENTATION = Path(__file__).parents[2] / "docs" / "mcp.md"


@pytest.fixture(autouse=True)
def _on_new_years_eve(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_local, "evaluation_date_today", lambda: NEW_YEARS_EVE)


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    root = tmp_path / "corpus"
    build_central(root)
    tell(root, WORDS)
    return root


def _objects(answer: Any) -> Iterator[dict[str, Any]]:
    """Every JSON object of an answer, at any depth."""
    if isinstance(answer, dict):
        yield answer
        for value in answer.values():
            yield from _objects(value)
    elif isinstance(answer, list):
        for item in answer:
            yield from _objects(item)


# --- the start of the act, the provision in the corpus, the citation ---


@pytest.mark.parametrize(
    ("act", "section_id", "valid", "status"),
    [
        (STARTED, "1", True, "in_effect"),
        (STARTED, "99", False, "in_effect"),
        (WAITING, "1", True, "not_in_effect"),
        (WAITING, "99", False, "not_in_effect"),
    ],
)
def test_a_citation_is_right_or_wrong_whether_or_not_the_act_has_started(
    corpus: Path, act: str, section_id: str, valid: bool, status: str
) -> None:
    """All four happen, so neither field can be read off the other one."""
    verdict = _answer(corpus, "validate_citation", citation=f"{act} § {section_id}")

    assert (verdict["valid"], verdict["act_commencement"]["commencement_status"]) == (valid, status)
    assert verdict["act_commencement"]["about"] == ABOUT


@pytest.mark.parametrize(
    ("act", "quote", "verified", "status"),
    [
        (STARTED, "skal ha en saksmappe", True, "in_effect"),
        (STARTED, "skal ha to saksmapper", False, "in_effect"),
        (WAITING, "ordnet måte", True, "not_in_effect"),
        (WAITING, "uordnet måte", False, "not_in_effect"),
    ],
)
def test_a_quote_stands_in_the_corpus_or_not_whether_or_not_the_act_has_started(
    corpus: Path, act: str, quote: str, verified: bool, status: str
) -> None:
    verdict = _answer(corpus, "verify_quote", slug=act, section_id="1", quote=quote)

    said = (verdict["verified"], verdict["act_commencement"]["commencement_status"])
    assert said == (verified, status)
    assert verdict["act_commencement"]["about"] == ABOUT


# --- the start of the act, the start of a provision ---


def test_a_provision_that_never_started_stands_in_an_act_that_has(tmp_path: Path) -> None:
    """``temporal_notice`` speaks of the provision, and the act's own status does not change."""
    mark = "1 Paragrafen er ikke satt i kraft (i kraft fra den tid Kongen bestemmer).\n"
    body = f"# Prøveloven\n\n## § 1. Formål\n\nTekst.\n\n## § 2. Avgift\n\nTekst.\n\n{mark}"
    records = {"nl-1": _record(slug="proveloven", title="Prøveloven")}
    _seed_corpus(tmp_path, records, body_for={"proveloven": body})
    tell(tmp_path, {"proveloven": "2006-01-01"})

    first, second = (
        _answer(tmp_path, "get_section", slug="proveloven", section_id=section_id)
        for section_id in ("1", "2")
    )

    assert first["temporal_notice"] is None
    assert "ikke satt i kraft" in str(second["temporal_notice"])
    assert first["act_commencement"] == second["act_commencement"]
    assert second["act_commencement"]["commencement_status"] == "in_effect"
    assert "provision_commencement" in second["act_commencement"]["about"]["does_not_determine"]


# --- no status without its subject ---


def test_no_status_of_an_act_stands_without_its_subject(corpus: Path) -> None:
    """Whatever tool serves it. Without a subject a status is that of the amendment or the
    provision that an entry of ``get_temporal_events`` names (``test_mcp_temporal_events.py``)."""
    server = build_server(corpus)
    answers = [wire(server, name, wanted).get("structured") for name, wanted in EXISTING_CALLS]
    said = [o for answer in answers for o in _objects(answer) if "commencement_status" in o]

    assert {told["commencement_status"] for told in said} == {"in_effect", "not_in_effect"}
    for told in said:
        subject = told["about"]["subject"] if "about" in told else told["commencement_about"]
        assert subject == WHOLE


def test_a_hit_that_names_a_section_says_that_the_status_is_the_acts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Beside a ``section_id`` a bare status would read as the status of the section."""
    records = {"nl-1": _record(slug="proveloven", title="Prøveloven")}
    _seed_corpus(tmp_path, records, body_for={"proveloven": "## § 1. Formål\n\nTekst.\n"})
    _write_embedding_file(tmp_path, "lover", "proveloven", [("1", [10, 0, 0])])
    monkeypatch.setattr(mcp, "_build_embedder", lambda: _FakeEmbedder([1.0, 0.0, 0.0]))
    tell(tmp_path, {"proveloven": "2006-01-01"})

    (hit,) = _answer(tmp_path, "semantic_search", query="formål")["results"]

    assert hit["section_id"] == "1"
    assert (hit["commencement_status"], hit["commencement_about"]) == ("in_effect", WHOLE)


# --- a recorded state ---


def test_a_recorded_state_says_what_its_words_are_about_and_gives_no_status(corpus: Path) -> None:
    _init_repository(corpus)
    _commit(corpus, "2026-12-01T12:00:00Z")

    verdict = _answer(
        corpus, "validate_citation", citation=f"{STARTED} § 1", recorded_at="2026-12-02"
    )

    assert verdict["act_commencement"] == {
        "about": ABOUT,
        "source_text": "2006-01-01",
        "dates": ["2006-01-01"],
    }


# --- the documentation ---


def test_the_documentation_has_the_words_that_the_answers_have() -> None:
    """In every sample answer, and in the table that says what answers each question."""
    text = DOCUMENTATION.read_text(encoding="utf-8")
    samples = re.findall(r"```json\n(.*?)```", text, re.DOTALL)
    answers = [json.loads(sample) for sample in samples if '"about"' in sample]
    said = [told["about"] for answer in answers for told in _objects(answer) if "about" in told]
    table = re.findall(r"^\| [^|]+ \(`([a-z_]+)`\) \|", text, re.MULTILINE)

    assert said == [ABOUT] * 3
    assert table == ABOUT["does_not_determine"]


def test_the_documentation_quotes_the_notice_that_get_law_puts_before_the_text() -> None:
    """The sample is an act whose start the King decides, on the day that the notice names."""
    lines = DOCUMENTATION.read_text(encoding="utf-8").splitlines()
    quoted = [line for line in lines if line.startswith("> **Commencement notice")]
    told = evaluate_act_commencement("Kongen bestemmer", date(2026, 12, 24))

    assert quoted == [with_commencement_notice("", told).strip()]
